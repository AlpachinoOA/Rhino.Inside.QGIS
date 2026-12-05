"""The live link (docs/05-SYNC.md). Host-free: a timer calls ``tick``.

Events are only hints that objects may have changed; the current state of both
sides decides what happens. That absorbs delete-and-add replacements, undo and redo.

The link supplies ``sync_scope``, ``resolve_refs``, ``selection_from``, ``select_on``
and ``rolled_back``.
"""
import logging
import time

from ..core.model import ChangeKind, SideName
from ..core.reconcile import QGIS, RHINO
from ..core.session import ConfirmationRequired

log = logging.getLogger(__name__)

DIRECTIONS = {"both": (QGIS, RHINO), "to_rhino": (RHINO,), "to_qgis": (QGIS,)}
SETTLE_SECONDS = 0.3
SELECTION_SECONDS = 0.1
CHUNK = 400  # objects per step of a large batch, so that both interfaces stay responsive


class LiveEngine:
    def __init__(self, link, notify, clock=time.monotonic):
        """``notify(kind, payload)`` receives "synced" (SyncResult), "paused" (reason)
        and "error" (message)."""
        self.link = link
        self._notify = notify
        self._clock = clock
        self.running = False
        self.direction = "both"
        self.sync_selection = True
        self.settle_seconds = SETTLE_SECONDS
        self._applying = False
        self.remaining = 0  # objects of a large batch still to be synced
        self._reset()

    def _reset(self):
        self._hints = set()  # identities known when the event arrived
        self._refs = {QGIS: set(), RHINO: set()}  # native objects to identify later
        self._full = False
        self._confirm_full = False
        self._removals = False  # a batch with deletions is never split: the mass-delete guard sees it whole
        self._changed_at = None
        self._selection_source = None
        self._selected_at = None

    @property
    def pending(self) -> bool:
        return bool(self._full or self._hints or self._refs[QGIS] or self._refs[RHINO])

    @property
    def comparing_everything(self) -> bool:
        """The next step, due now, compares the whole model."""
        return self._full and self._clock() - self._changed_at >= self.settle_seconds

    @property
    def idle(self) -> bool:
        return not self.pending and self._selection_source is None

    # -- control ---------------------------------------------------------------
    def start(self, direction="both", confirmed=False):
        """Begins with a full comparison. The caller shows a preview first; ``confirmed`` means the user agreed to what it
        showed, so that first comparison may apply it (a mass deletion included) instead of pausing again."""
        self._confirm_full = bool(confirmed)
        if direction not in DIRECTIONS:
            raise ValueError(f"unknown direction '{direction}'")
        self.direction = direction
        self.running = True
        self._full = True
        self._changed_at = self._clock()

    def pause(self):
        """Changes keep being collected and are handled on resume."""
        self.running = False

    def stop(self):
        self.running = False
        self._reset()

    def request_rescan(self):
        """Compare everything at the next tick."""
        self._full = True
        self._changed_at = self._clock()

    # -- events ------------------------------------------------------------------
    def on_event(self, event):
        if self._applying:
            return  # our own writes; the baseline already describes them
        if event.kind is ChangeKind.ROLLBACK:
            self._hints.clear()
            self._refs = {QGIS: set(), RHINO: set()}
            self._full = False
            if self.running:
                self.running = False
                self._notify("paused", "Edits were discarded in QGIS. Rhino still has those changes. "
                                       "Pull to bring them back, or resolve them in favour of QGIS.")
            return
        if event.kind is ChangeKind.SELECT:
            if self.running and self.sync_selection:
                self._selection_source = event.side
                self._selected_at = self._clock()
            return
        if event.kind is ChangeKind.RESCAN:
            self._full = True
        else:
            if event.kind is ChangeKind.DELETE:
                self._removals = True
            if event.uuid:
                self._hints.add(event.uuid)
            if event.native_ref:
                self._refs[event.side].add(event.native_ref)
        self._changed_at = self._clock()

    # -- work --------------------------------------------------------------------
    def tick(self, busy=False):
        """``busy`` means a command or edit is still in progress."""
        if not self.running or busy or self._applying:
            return
        now = self._clock()
        if self.pending and now - self._changed_at >= self.settle_seconds:
            self._sync()
        if self._selection_source is not None and now - self._selected_at >= SELECTION_SECONDS \
                and not self.pending:
            self._mirror_selection()

    def _guarded(self, work):
        self._applying = True
        try:
            return work()
        finally:
            self._applying = False

    def _sync(self):
        full, hints, refs, removals = self._full, self._hints, self._refs, self._removals
        confirm = bool(full and self._confirm_full)
        if full:
            self._confirm_full = False
        self._full, self._hints, self._refs = False, set(), {QGIS: set(), RHINO: set()}
        self._removals = False

        def work():
            scope = None
            if full:
                self.remaining = 0  # a whole comparison covers any unfinished batch
            else:
                scope = hints | self.link.resolve_refs(QGIS, refs[QGIS]) | self.link.resolve_refs(RHINO, refs[RHINO])
                if not scope:
                    return None
                if len(scope) > CHUNK and not removals:
                    ordered = sorted(scope)
                    scope, rest = set(ordered[:CHUNK]), set(ordered[CHUNK:])
                    self._hints |= rest  # the next tick continues, after the interfaces had a turn
                    self.remaining = len(rest)
                else:
                    self.remaining = 0
            if confirm:
                return self.link.sync_scope(DIRECTIONS[self.direction], scope, confirmed=True)
            return self.link.sync_scope(DIRECTIONS[self.direction], scope)

        def batched():
            with self.link.batch():
                return work()

        try:
            result = self._guarded(batched)
        except ConfirmationRequired as request:
            self.running = False
            self._full = True
            self._notify("paused", " ".join(request.reasons) + " Use Push or Pull to review and confirm.")
        except Exception as error:  # a broken document or layer must stop the link, not loop
            log.exception("Live sync failed")
            self.running = False
            self._full = True
            self._notify("error", str(error))
        else:
            if self.remaining and self._hints:
                self._changed_at = self._clock() - self.settle_seconds
            if result is not None:
                self._notify("synced", result)

    def _mirror_selection(self):
        source, self._selection_source = self._selection_source, None
        target = RHINO if source is SideName.QGIS else QGIS
        try:
            self._guarded(lambda: self.link.select_on(target, self.link.selection_from(source)))
        except Exception:
            log.exception("Selection sync failed")
