"""Live engine, scoped sync, conflict resolution and every reconciliation row."""
import random
import unittest

from rhino_inside_qgis.app.live import LiveEngine
from rhino_inside_qgis.core.hashing import attribute_hashes
from rhino_inside_qgis.core.model import ChangeEvent, ChangeKind, SideName
from rhino_inside_qgis.core.reconcile import QGIS, RHINO, Baseline, SideBaseline, reconcile
from tests.unit.test_linkstore import LinkedFake, LinkFileCase


class Clock:
    now = 0.0

    def __call__(self):
        return self.now


class EventingFake(LinkedFake):
    """Reports user edits, and also its own writes during apply, as real hosts do."""

    def __init__(self, name):
        super().__init__()
        self.name, self.sink, self.selected, self.sequence = name, None, set(), 0

    def emit(self, uuid, kind=ChangeKind.MODIFY):
        if self.sink:
            self.sequence += 1
            self.sink(ChangeEvent(self.name, kind, f"id-{uuid}", self.sequence, uuid=uuid))

    def edit(self, uuid, geom="g1", **attributes):
        self.put(uuid, geom, **attributes)
        self.emit(uuid)

    def erase(self, uuid):
        del self.objects[uuid]
        self.emit(uuid, ChangeKind.DELETE)

    def apply(self, operations, tick=None):
        results = super().apply(operations, tick)
        for operation in operations:
            self.emit(operation.uuid)
        return results

    def resolve(self, refs):
        return {r[3:] for r in refs}

    def get_selection(self):
        return set(self.selected)

    def set_selection(self, uuids):
        self.selected = set(uuids)
        self.emit("", ChangeKind.SELECT)


class RhinoFake(EventingFake):
    def detach(self, uuid):
        from dataclasses import replace

        self.objects[uuid + "-copy"] = replace(self.objects.pop(uuid), uuid=uuid + "-copy")


class LiveCase(LinkFileCase):
    def setUp(self):
        super().setUp()
        self.q, self.r = EventingFake(SideName.QGIS), RhinoFake(SideName.RHINO)
        from rhino_inside_qgis.app.linking import ActiveLink
        from rhino_inside_qgis.core import linkstore

        settings, layers, state = linkstore.load(self.path)
        self.link = ActiveLink(self.path, None, layers, state, self.q, self.r)
        self.clock, self.messages = Clock(), []
        self.engine = LiveEngine(self.link, lambda k, p: self.messages.append((k, p)), self.clock)
        self.q.sink = self.r.sink = self.engine.on_event

    def settle(self, busy=False):
        self.clock.now += 1
        self.engine.tick(busy)
        self.clock.now += 1
        self.engine.tick(busy)

    def go_live(self, *uuids, direction="both"):
        for uuid in uuids:
            self.q.put(uuid, name=uuid, height="3")
        self.engine.start(direction)
        self.settle()
        self.messages.clear()

    def synced(self):
        return [p for k, p in self.messages if k == "synced"]


class LiveTests(LiveCase):
    def test_edits_travel_both_ways_and_own_writes_do_not_echo(self):
        self.go_live("a", "b")
        self.q.edit("a", "g2", name="a", height="3")
        self.r.edit("b", "g1", name="b", height="9")
        self.settle()
        self.assertEqual(self.q.contents(), self.r.contents())
        self.assertTrue(self.engine.idle, "our own writes were queued again")
        writes = (self.q.writes, self.r.writes)
        self.settle()
        self.assertEqual((self.q.writes, self.r.writes), writes)

    def test_waits_until_quiet_and_not_busy(self):
        self.go_live("a")
        self.q.edit("a", "g2")
        self.clock.now += 0.1
        self.engine.tick()
        self.q.edit("a", "g3")
        self.clock.now += 0.25
        self.engine.tick()
        self.assertEqual(self.r.objects["a"].geom_hash, "g1", "synced while still changing")
        self.settle(busy=True)
        self.assertEqual(self.r.objects["a"].geom_hash, "g1", "synced during a command")
        self.settle()
        self.assertEqual(self.r.objects["a"].geom_hash, "g3")
        self.assertEqual(len(self.synced()), 1)

    def test_only_changed_objects_are_compared(self):
        self.go_live("a", "b")
        self.r.put("b", "unannounced")  # no event
        self.q.edit("a", "g2", name="a", height="3")
        self.settle()
        self.assertEqual(self.q.objects["b"].geom_hash, "g1")
        self.engine.on_event(ChangeEvent(SideName.RHINO, ChangeKind.RESCAN, "", 99))
        self.settle()
        self.assertEqual(self.q.objects["b"].geom_hash, "unannounced")

    def test_add_delete_and_replace_as_delete_plus_add(self):
        self.go_live("a", "b", "c")
        self.r.erase("a")
        self.r.edit("a", "replaced", name="a", height="3")
        self.r.edit("new", "g9")
        self.q.erase("b")
        self.settle()
        self.assertEqual(self.q.contents(), self.r.contents())
        self.assertEqual(sorted(self.q.objects), ["a", "c", "new"])

    def test_pause_collects_and_resume_catches_up(self):
        self.go_live("a")
        self.engine.pause()
        self.q.edit("a", "g2")
        self.settle()
        self.assertEqual(self.r.objects["a"].geom_hash, "g1")
        self.assertTrue(self.engine.pending)
        self.engine.start()
        self.settle()
        self.assertEqual(self.r.objects["a"].geom_hash, "g2")

    def test_one_way_leaves_the_other_direction_alone(self):
        self.go_live("a", "b", direction="to_rhino")
        self.q.edit("a", "q2", name="a", height="3")
        self.r.edit("b", "r2", name="b", height="3")
        self.settle()
        self.assertEqual((self.r.objects["a"].geom_hash, self.q.objects["b"].geom_hash), ("q2", "g1"))
        self.assertEqual(self.synced()[-1].waiting, 1)

    def test_mass_delete_pauses_and_deletes_nothing(self):
        self.go_live(*"abcdefgh")
        for uuid in "abc":
            self.r.erase(uuid)
        self.settle()
        self.assertEqual(len(self.q.objects), 8)
        self.assertFalse(self.engine.running)
        self.assertEqual(self.messages[-1][0], "paused")

    def test_going_live_after_the_user_confirmed_the_preview_applies_it(self):
        self.go_live(*"abcdefgh")
        for uuid in "abc":
            self.r.erase(uuid)
        self.settle()
        self.assertFalse(self.engine.running)
        self.engine.start("both")   # without the user's yes the guard pauses again
        self.settle()
        self.assertFalse(self.engine.running)
        self.assertEqual(len(self.q.objects), 8)
        self.engine.start("both", confirmed=True)   # the user saw the preview and said yes
        self.settle()
        self.assertTrue(self.engine.running)
        self.assertEqual(sorted(self.q.objects), list("defgh"))
        for uuid in "de":   # and only that first comparison was confirmed
            self.r.erase(uuid)
        self.r.erase("f")
        self.settle()
        self.assertFalse(self.engine.running)

    def test_one_delete_in_a_small_link_is_normal(self):
        self.go_live("a", "b")
        self.r.erase("a")
        self.settle()
        self.assertEqual(sorted(self.q.objects), ["b"])

    def test_rollback_pauses_without_pushing_or_reapplying(self):
        self.go_live("a")
        self.engine.on_event(ChangeEvent(SideName.QGIS, ChangeKind.ROLLBACK, "", 1))
        self.settle()
        self.assertFalse(self.engine.running)
        self.assertEqual(self.messages[-1][0], "paused")

    def test_a_broken_host_stops_the_link_instead_of_looping(self):
        self.go_live("a")

        def broken(uuids=None):
            raise RuntimeError("another document")

        self.r.snapshot = broken
        self.q.edit("a", "g2")
        with self.assertLogs("rhino_inside_qgis", "ERROR"):
            self.settle()
        self.assertEqual((self.engine.running, self.messages[-1][0]), (False, "error"))

    def test_a_failing_object_is_not_retried_in_a_loop(self):
        self.go_live("a")
        self.r.fail.add("a")
        self.q.edit("a", "g2")
        for _ in range(4):
            self.settle()
        self.assertEqual(len(self.synced()), 1)
        self.r.fail.clear()
        self.q.edit("a", "g3")
        self.settle()
        self.assertEqual(self.r.objects["a"].geom_hash, "g3")

    def test_selection_is_mirrored_once_without_echo(self):
        self.go_live("a", "b")
        self.q.set_selection({"b"})
        self.settle()
        self.assertEqual(self.r.selected, {"b"})
        self.assertTrue(self.engine.idle)
        self.engine.sync_selection = False
        self.r.set_selection({"a"})
        self.settle()
        self.assertEqual(self.q.selected, {"b"})


class CommitTests(LiveCase):
    def test_identities_are_relearned_after_every_commit(self):
        self.go_live("a")
        calls = []
        self.q.refresh_identities = lambda: calls.append(True)
        self.link.committed()
        self.link.committed()  # also when no baseline is waiting
        self.assertEqual(len(calls), 2)


class ResolutionTests(LiveCase):
    def conflict(self, make):
        self.go_live("a", "b")
        make()
        self.settle()
        found = self.link.conflicts()
        self.assertEqual(len(found), 1, found)
        return found[0]

    def both_geometry(self):
        self.q.put("a", "q2", name="a", height="3")
        self.r.put("a", "r2", name="a", height="3")
        self.q.emit("a")

    def test_geometry_conflict_each_winner(self):
        for winner, expected in (("qgis", "q2"), ("rhino", "r2")):
            self.setUp()
            conflict = self.conflict(self.both_geometry)
            self.link.resolve(conflict, winner)
            self.assertEqual({self.q.objects["a"].geom_hash, self.r.objects["a"].geom_hash}, {expected})
            self.assertEqual(self.link.conflicts(), [])

    def test_resolving_one_key_keeps_other_pending_changes(self):
        def make():
            self.q.put("a", name="a", height="4", note="only in qgis")
            self.r.put("a", name="a", height="5")
            self.engine.pause()

        self.go_live("a", "b")
        make()
        conflict = self.link.conflicts()[0]
        self.assertEqual((conflict.kind, conflict.key), ("attribute", "height"))
        self.link.resolve(conflict, "rhino")
        self.assertEqual(self.q.objects["a"].attributes["height"], "5")
        self.assertEqual(self.q.objects["a"].attributes["note"], "only in qgis", "an unrelated edit was lost")
        self.assertEqual(self.link.preview().counts(), {"update_attributes in rhino": 1})

    def test_delete_against_modify_either_way(self):
        for winner, survives in (("qgis", False), ("rhino", True)):
            self.setUp()

            def make():
                del self.q.objects["a"]
                self.r.edit("a", "changed", name="a", height="3")

            conflict = self.conflict(make)
            self.link.resolve(conflict, winner)
            self.assertEqual(("a" in self.q.objects, "a" in self.r.objects), (survives, survives))
            self.assertEqual(self.link.conflicts(), [])

    def test_keep_both(self):
        conflict = self.conflict(self.both_geometry)
        self.link.resolve(conflict, "both")
        self.assertEqual(self.q.contents(), self.r.contents())
        self.assertEqual(sorted(v[0] for v in self.q.contents().values()), ["g1", "q2", "r2"])
        self.assertEqual(self.link.conflicts(), [])


class ReconciliationTableTests(unittest.TestCase):
    """Every row of the table in docs/05-SYNC.md."""

    def run_row(self, qgis, rhino, baseline):
        from rhino_inside_qgis.core.model import ObjectRecord

        records = lambda value: {} if value is None else {"u": ObjectRecord("u", "point", geom_hash=value)}
        base = {} if baseline is None else {"u": Baseline(SideBaseline(baseline), SideBaseline(baseline))}
        plan = reconcile(records(qgis), records(rhino), base, attribute_hashes)
        actions = [f"{a.operation.kind.value}:{a.target.value}" for a in plan.actions]
        return actions, [c.kind for c in plan.conflicts], plan.forgotten

    def test_all_rows(self):
        rows = [
            (("b", "b", "b"), ([], [], [])),  # same, same
            (("c", "b", "b"), (["update_geometry:rhino"], [], [])),
            (("b", "c", "b"), (["update_geometry:qgis"], [], [])),
            (("c", "c", "b"), ([], [], [])),  # equal results
            (("c", "d", "b"), ([], ["geometry"], [])),
            ((None, "b", "b"), (["delete:rhino"], [], [])),
            (("b", None, "b"), (["delete:qgis"], [], [])),
            ((None, "c", "b"), ([], ["delete_modify"], [])),
            (("c", None, "b"), ([], ["delete_modify"], [])),
            ((None, None, "b"), ([], [], ["u"])),
            (("n", None, None), (["create:rhino"], [], [])),
            ((None, "n", None), (["create:qgis"], [], [])),
            (("n", "n", None), ([], [], [])),  # adopt
            (("n", "m", None), ([], ["no_baseline"], [])),
        ]
        for inputs, expected in rows:
            self.assertEqual(self.run_row(*inputs), expected, inputs)


class SoakTests(LiveCase):
    def test_a_thousand_random_operations_converge_through_events(self):
        rng = random.Random(7)
        self.go_live(*[f"s{i}" for i in range(40)])
        operations, counter = 0, 0
        while operations < 1000:
            touched, deletes = set(), 0
            for _ in range(rng.randint(1, 6)):
                side = rng.choice((self.q, self.r))
                free = sorted(set(side.objects) - touched)
                choice = rng.choice(("add", "geometry", "geometry", "attribute", "delete"))
                counter += 1
                if choice == "delete" and (deletes or len(side.objects) < 15):
                    choice = "geometry"
                if choice == "add" or not free:
                    uuid = f"n{counter}"
                    side.edit(uuid, f"g{counter}", a="1")
                else:
                    uuid = rng.choice(free)
                    old = side.objects[uuid]
                    if choice == "delete":
                        side.erase(uuid)
                        deletes += 1
                    elif choice == "geometry":
                        side.edit(uuid, f"g{counter}", **old.attributes)
                    else:
                        side.edit(uuid, old.geom_hash, **{**old.attributes, rng.choice("abc"): str(counter)})
                touched.add(uuid)
                operations += 1
            self.settle()
            self.assertTrue(self.engine.running, self.messages[-3:])
            self.assertTrue(self.engine.idle)
            self.assertEqual(self.q.contents(), self.r.contents(), f"after {operations} operations")
        self.assertTrue(self.link.preview().is_empty)


if __name__ == "__main__":
    unittest.main()
