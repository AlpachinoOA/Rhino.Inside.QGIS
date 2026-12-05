"""The single owner of application state. Both interfaces call only this class."""
import logging
from contextlib import contextmanager
import os
import time
from datetime import datetime
from dataclasses import replace
from typing import Callable, List

from ..core import linkstore
from ..core.model import Issue, Severity
from ..core.schema import SchemaError
from ..core.session import ConfirmationRequired
from .arcify import ArcifyService
from .attributes import AttributeService
from .bake import bake
from .gh_service import GhService
from .live import LiveEngine
from .state import AppState, LinkStatus, RhinoStatus

log = logging.getLogger(__name__)
Listener = Callable[[AppState], None]


# beyond this Rhino's display and modelling tools get visibly inaccurate
FAR_IMPORT_METRES = 20_000


class HostError(Exception):
    """A failure with a stable code, a message and a suggested fix."""

    def __init__(self, code: str, message: str, suggested_action: str = "", restart_required: bool = False):
        super().__init__(f"{code}: {message}")
        self.code = code
        self.message = message
        self.suggested_action = suggested_action
        self.restart_required = restart_required


def describe_plan(plan) -> str:
    if plan.is_empty:
        return "Both sides match."
    lines = [f"{count} \u00d7 {name}" for name, count in sorted(plan.counts().items())]
    if plan.conflicts:
        lines.append(f"{len(plan.conflicts)} conflict(s), which neither push nor pull will change")
    lines.extend(plan.confirmation_reasons)
    return "\n".join(lines)


def describe_result(name, result) -> str:
    parts = [f"{name}: {result.applied} change(s) applied"]
    if getattr(result, "cancelled", False):
        parts.append("cancelled; the rest is still pending")
    if result.issues:
        parts.append(f"{len(result.issues)} issue(s)")
    if result.conflicts:
        parts.append(f"{result.conflicts} conflict(s) left untouched")
    if result.waiting:
        parts.append(f"{result.waiting} change(s) waiting for the other direction")
    return ", ".join(parts) + "."


class Controller:
    """``host`` provides is_running, version, start, show_window, open_grasshopper and
    unsaved_work. ``links`` provides create and open (see linking.ActiveLink). Both are
    injected so the controller runs without QGIS or Rhino."""

    MAX_ISSUES = 200

    def __init__(self, host, links=None, clock=time.monotonic):
        self._clock, self._checked_file_at, self._saved_as_reported = clock, 0.0, ""
        self._host = host
        self._links = links
        self._gh = None
        self.progress = None  # set by the interface: callable(done, total) -> continue?
        self._busy_depth = 0
        self.changes = 0
        self._transferring = False
        self._settle_seconds = None
        self.draw_by_height_default = True  # what a new link does; the user's setting
        self._link = None
        self._live = None
        self._listeners: List[Listener] = []
        self._state = AppState()
        if host.is_running():  # adopt a Rhino core left running by a plugin reload
            self._state = AppState(rhino=RhinoStatus.RUNNING, rhino_version=host.version())

    @property
    def state(self) -> AppState:
        return self._state

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        self._listeners.append(listener)
        self._notify_one(listener)

        def unsubscribe():
            if listener in self._listeners:
                self._listeners.remove(listener)

        return unsubscribe

    def _notify_one(self, listener: Listener) -> None:
        try:
            listener(self._state)
        except Exception:  # one broken view must not break the others
            log.exception("A state listener failed")

    def _set(self, **changes) -> None:
        self._state = replace(self._state, **changes)
        for listener in list(self._listeners):
            self._notify_one(listener)

    def report(self, issue: Issue) -> None:
        self._set(issues=(self._state.issues + (issue,))[-self.MAX_ISSUES:])

    def clear_issues(self) -> None:
        self._set(issues=())

    def dismiss_issues(self, codes) -> None:
        """Removes the problems with these codes from the list. Nothing else changes."""
        codes = set(codes)
        self._set(issues=tuple(i for i in self._state.issues if i.code not in codes))

    def start_rhino(self) -> bool:
        if not self._state.can_start:
            return self._state.is_running
        self._set(rhino=RhinoStatus.STARTING, error_code="", error_message="")
        try:
            self._host.start()
            self._set(rhino=RhinoStatus.RUNNING, rhino_version=self._host.version())
            log.info("Rhino %s is running", self._state.rhino_version)
            adopt = getattr(self._links, "adopt_project_crs", None)
            if adopt is not None:
                try:
                    adopt()
                except Exception:  # a convenience; never a reason to stop Rhino from starting
                    log.exception("Could not copy the QGIS project's coordinate system to the Rhino document")
            return True
        except HostError as error:
            self._fail(error)
        except Exception as error:
            log.exception("Unexpected error while starting Rhino")
            self._fail(HostError("E_UNEXPECTED", str(error), "See the log file.", restart_required=True))
        return False

    def _fail(self, error: HostError) -> None:
        log.error("%s", error)
        status = RhinoStatus.RESTART_REQUIRED if error.restart_required else RhinoStatus.FAILED
        self._set(rhino=status, error_code=error.code, error_message=error.message)
        self.report(Issue(Severity.ERROR, error.code, error.message, error.suggested_action))

    def _host_action(self, name: str, action: Callable[[], None]) -> bool:
        if not self._state.is_running:
            self.report(Issue(Severity.WARNING, "W_NOT_RUNNING", f"{name} needs Rhino to be running.",
                              "Start Rhino first."))
            return False
        try:
            action()
            return True
        except Exception as error:
            log.exception("%s failed", name)
            self.report(Issue(Severity.ERROR, "E_ACTION", f"{name} failed: {error}", "See the log file."))
            return False

    def show_rhino(self) -> bool:
        return self._host_action("Show Rhino", self._host.show_window)

    def open_grasshopper(self) -> bool:
        return self._host_action("Open Grasshopper", self._host.open_grasshopper)

    @contextmanager
    def _busy(self, label=""):
        """Shows progress for slow work. The live link waits until it is over."""
        step = getattr(self.progress, "step", None)
        self._busy_depth += 1
        was, self._transferring = self._transferring, True
        try:
            if step is not None:
                if label:
                    step(label)
                if self._link is not None:
                    self._link.report_to(step)
            yield
        finally:
            self._busy_depth -= 1
            self._transferring = was
            if not self._busy_depth:
                if self._link is not None and hasattr(self._link, "report_to"):
                    self._link.report_to(None)
                finish = getattr(self.progress, "finish", None)
                if finish:
                    finish()

    # -- linking -------------------------------------------------------------
    @property
    def link(self):
        return self._link

    def create_link(self, path, crs, origin, sources, rhino_layers, **display) -> bool:
        """``display`` optionally sets proxy_mode and quality."""
        display.setdefault("draw_by_height", self.draw_by_height_default)

        def create():
            with self._busy("Creating the link"):
                self._links.reporter = getattr(self.progress, "step", None)
                link, issues = self._links.create(path, crs, origin, sources, rhino_layers, **display)
                self._adopt_link(link)
            for issue in issues:
                self.report(issue)

        return self._link_action("Create link", create)

    # -- one-click link from the Rhino window ------------------------------
    def quick_link_options(self):
        """What a new link from the Rhino model would look like, or None."""
        found = []
        self._link_action("New link", lambda: found.append(self._links.quick_options()))
        return found[0] if found else None

    def document_system(self):
        """(coordinate system, origin) of the Rhino document, or None."""
        found = getattr(self._links, "document_system", None)
        try:
            return found() if found is not None and self.state.is_running else None
        except Exception:
            return None

    def search_crs(self, text):
        """Suggestions for a coordinate system being typed. Quiet: it runs on every key."""
        try:
            return self._links.crs_search(text)
        except Exception:
            log.exception("Coordinate system search failed")
            return []

    def quick_link(self, path, crs, origin, layers, drawing_layers=False, go_live=False, auto_save=True,
                   compact=False) -> bool:
        """Creates the link for the model's own layers and brings the model into QGIS."""
        arguments = {}

        def check():
            arguments.update(self._links.quick_arguments(path=path, crs=crs, origin=origin, layers=list(layers),
                                                         drawing_layers=drawing_layers))
            if compact:
                arguments["compact"] = True

        if not self._link_action("New link", check):
            return False
        if not self.create_link(**arguments):
            return False
        if auto_save and not self.set_auto_commit(True):
            return False
        result = self.pull()  # Rhino to QGIS
        if result is None:
            return False
        if go_live and not self.set_live(True, "both"):
            return False
        count = result.applied
        self._set(link_summary=f"New link: {count} item(s) brought into QGIS."
                               + (" Live." if go_live else " Use Pull from Rhino after changes, or Go live."))
        return True

    def open_link(self, path) -> bool:
        self._offer = None
        self._pending_open = path

        def run():
            with self._busy("Opening the link"):
                self._adopt_link(self._links.open(path))

        done = self._link_action("Open link", run)
        if not done and self._state.issues and self._state.issues[-1].code == "E_LINK_UNITS":
            units = self._units_of(path)
            self._offer = (f"{self._state.issues[-1].message}\n\nSwitch the model to {units} and open the link? "
                           "The objects keep their real size (they are scaled).", "match_units")
        return done

    def link_offer(self):
        """(question, command) a window can put to the user after an open that needs a decision; once."""
        offer, self._offer = getattr(self, "_offer", None), None
        return offer

    @staticmethod
    def _units_of(path):
        from ..core import linkstore

        try:
            return linkstore.load(path)[0].rhino_units
        except Exception:
            return "the link's units"

    def match_units_and_open(self) -> bool:
        path = getattr(self, "_pending_open", "")
        if not path or not hasattr(self._links, "match_units"):
            return False

        def run():
            self._links.match_units(self._units_of(path))

        if not self._link_action("Switch the units", run):
            return False
        self.clear_issues()
        return self.open_link(path)

    def start_over_from_qgis(self) -> bool:
        def run():
            self._need_link()
            self._link.start_over_from_qgis()
            if self._live is not None:
                self._live.request_rescan()
            self.clear_issues()
            self._set(link_summary="The QGIS features now count as new for this model. Preview to see what will be made.")

        return self._link_action("Bring the QGIS features into this model", run)

    def _check_model(self):
        """A link opened in a model that has none of its objects would delete everything in QGIS: say so, and offer the way out."""
        try:
            known, present = self._link.model_match()
        except Exception:
            log.debug("Could not compare the link with the model", exc_info=True)
            return
        if known and present == 0:
            text = (f"This link remembers {known} objects, and none of them is in this Rhino model "
                    "(it was made with another model, or they were deleted).")
            self.report(Issue(Severity.WARNING, "W_MODEL_MISMATCH", text,
                              "Syncing as it is would delete the QGIS features. Bring the QGIS features into this model instead, or open the right model."))
            self._offer = (text + "\n\nSyncing as it is would delete the features in QGIS. Bring the QGIS features into this model instead? "
                           "Nothing is deleted; you see a preview first.", "adopt_qgis")
            self._set(link_summary="None of the link's objects is in this Rhino model. See Problems.")

    def end_link(self) -> bool:
        """Saves the linked layers, closes the link and lets go of Rhino's side of it."""
        if self._link is None:
            return False
        problems = []
        try:
            if hasattr(self._link.qgis, "commit"):
                problems = self._link.qgis.commit()
        except Exception as error:
            problems = [str(error)]
        if problems:
            self.report(Issue(Severity.ERROR, "E_SAVE", "The link was not closed: " + "; ".join(problems)[:300],
                              "Fix the layers that cannot be saved, or stop editing them, then close the link again."))
            return False
        self.close_link()
        self._set(link_summary="The link is closed and saved.")
        return True

    def close_link(self) -> None:
        if self._live is not None:
            self._live.stop()
            self._live = None
        if self._link is not None:
            self._link.close()
            self._link = None
            restore = getattr(self._links, "restore_coordinates", None)
            if restore is not None:
                try:
                    restore()
                except Exception:
                    log.debug("Could not restore the coordinate display", exc_info=True)
        self._set(link=LinkStatus.NONE, link_name="", link_summary="", conflicts=())

    def _adopt_link(self, link):
        self.close_link()
        self._link = link
        publish = getattr(self._links, "publish_system", None)
        if publish is not None:
            try:
                publish(link)
            except Exception:  # a convenience for the document; never a reason to refuse a link
                log.exception("Could not copy the link's coordinate system to the Rhino document")
        show = getattr(self._links, "show_coordinates", None)
        if show is not None:
            try:
                show(link.settings)
            except Exception:  # a convenience for reading numbers; never a reason to refuse a link
                log.debug("Could not show the link's coordinates in QGIS", exc_info=True)
        if hasattr(link, "sync_scope"):
            self._live = LiveEngine(link, self._on_live)
            self._live.sync_selection = self._state.selection_sync
            if self._settle_seconds is not None:
                self._live.settle_seconds = self._settle_seconds
            # subscribed from the start, so that changes made while paused are not missed
            link.qgis.subscribe(self._live.on_event)
            link.rhino.subscribe(self._live.on_event)
        self._set(link=LinkStatus.MANUAL, link_name=link.name, link_summary="Linked. Preview to see changes.")
        self._saved_as_reported = ""
        if getattr(link, "unclean", False):
            self.report(Issue(Severity.WARNING, "W_UNCLEAN",
                              "The link was not closed properly last time (a crash or a forced quit?).",
                              "Unsaved QGIS edits of that session are gone and Rhino may be ahead. Preview "
                              "before syncing."))
        self._check_saved_as()
        self._check_model()

    def _link_action(self, name, action) -> bool:
        if not self._state.is_running:
            self.report(Issue(Severity.WARNING, "W_NOT_RUNNING", f"{name} needs Rhino to be running.",
                              "Start Rhino first."))
            return False
        try:
            action()
            return True
        except HostError as error:
            log.error("%s", error)
            self.report(Issue(Severity.ERROR, error.code, error.message, error.suggested_action))
        except SchemaError as error:
            self.report(Issue(Severity.ERROR, "E_ATTRIBUTE", str(error)))
        except Exception as error:
            log.exception("%s failed", name)
            self.report(Issue(Severity.ERROR, "E_LINK", f"{name} failed: {error}", "See the log file."))
        return False

    def _need_link(self):
        if self._link is None:
            raise HostError("E_NO_LINK", "No link is open.", "Create or open a link first.")

    # -- coordinate systems ------------------------------------------------
    def preview_coordinates(self, **request):
        """``request``: mode ("set" or "change"), crs, vertical, height_unit."""
        found = []

        def run():
            self._need_link()
            found.append(self._links.plan_rebase(self._link, request))

        self._link_action("Preview the coordinate change", run)
        return found[0] if found else None

    def change_coordinates(self, **request) -> bool:
        return self._replace_link("Change the coordinate system", "Coordinate system updated. ",
                                  lambda: self._links.rebase(self._link, request))

    # -- anchor ------------------------------------------------------------
    def preview_anchor(self, **request):
        """``request``: model_point, map_point, rotation or second_model and
        second_map, keep ("model" or "map")."""
        return self._read_from_link("Preview the anchor", lambda: self._links.plan_anchor(self._link, request))

    def move_anchor(self, **request) -> bool:
        return self._replace_link("Move the anchor", "Anchor moved. ",
                                  lambda: self._links.anchor(self._link, request))

    def pick_rhino_point(self, prompt):
        """A point picked in the Rhino window, or None."""
        return self._read_from_link("Pick a point in Rhino", lambda: self._links.pick_point(prompt))

    def rhino_earth_anchor(self):
        """Anchor values from the Rhino file's Earth location, or None without one."""
        return self._read_from_link("Read Rhino's Earth anchor", lambda: self._links.earth_anchor(self._link))

    def _read_from_link(self, name, read):
        found = []

        def run():
            self._need_link()
            found.append(read())

        self._link_action(name, run)
        return found[0] if found else None

    def _replace_link(self, name, done, work) -> bool:
        """``work()`` rewrites the open link and returns (reopened link, plan)."""
        def run():
            self._need_link()
            path = self._link.path
            if self._live is not None:
                self._live.stop()
                self._link.qgis.unsubscribe()
                self._link.rhino.unsubscribe()
            try:
                fresh, change = work()
            except Exception:
                self._link = self._live = None
                self._set(link=LinkStatus.NONE, link_name="", link_summary="", conflicts=())
                try:  # reopen what is on disk, so that the user can see its state
                    self._adopt_link(self._links.open(path))
                except Exception:
                    log.exception("Could not reopen the link")
                raise
            self._link = self._live = None
            self._adopt_link(fresh)
            self._set(link_summary=done + change.text().split("\n")[0])

        return self._link_action(name, run)

    # -- linked layers -----------------------------------------------------
    def add_linked_layer(self, family="", rhino_path="", source=None) -> bool:
        def run():
            self._need_link()
            skipped = []  # what could not be copied from the QGIS layer
            options = {} if source is None else {"issues": skipped}
            table = self._links.add_layer(self._link, family, rhino_path, source, **options)
            self._after_mapping(f"'{table}' is now part of the link. Push or pull to fill it.")
            for issue in skipped:
                self.report(issue)

        return self._link_action("Add a layer", run)

    def import_into_rhino(self, paths):
        """"Import shapefile" as the Rhino side offers it. With a link open the file joins
        the link; without one its features simply become Rhino objects with their keys."""
        if self._link is not None:
            return self.import_shapefiles(paths)
        done = []

        def run():
            if not self._state.is_running:
                raise HostError("W_NOT_RUNNING", "Rhino is not running.")
            for path in paths:
                with self._busy("Importing the shapefile"):
                    done.append(self._links.shapefile_to_rhino(path))
                for problem in done[-1]["problems"][:50]:
                    self.report(Issue(Severity.WARNING, "W_IMPORT", problem))

        self._link_action("Import shapefile", run)
        if not done:
            return None
        report = "\n\n".join(result["report"] for result in done)
        self._set(link_summary=done[-1]["report"].split("\n")[0])
        return {"report": report, "features": sum(r["features"] for r in done),
                "problems": [p for r in done for p in r["problems"]]}

    def rhino_encode(self, geometry) -> bytes:
        """Rhino geometry in the stored form that Grasshopper decodes."""
        return self._links.encode(geometry)

    def read_shapefile(self, path, limit=None):
        """The features of a file as Rhino geometry and values, placed as an import would
        place them. Changes nothing. Raises when it cannot be read."""
        if not self._state.is_running:
            raise HostError("W_NOT_RUNNING", "Rhino is not running.")
        return self._links.read_shapefile(self._link, path, limit)[0]

    def import_shapefiles(self, paths, send=True):
        """Brings .shp files into the open link and, with ``send``, on into Rhino.
        Returns {"tables", "features", "report"}, or None after reporting the problem."""
        done = {"tables": [], "features": 0}
        warnings = []  # reported last: the push that follows starts a fresh Issues list

        def run():
            self._need_link()
            if not self._state.is_running:
                raise HostError("W_NOT_RUNNING", "Rhino is not running.")
            for path in paths:
                with self._busy("Importing the shapefile"):
                    table, count = self._links.import_file(self._link, path, warnings)
                done["tables"].append(table)
                done["features"] += count
                far = self._links.distance_from_origin(self._link, table)
                if far > FAR_IMPORT_METRES:
                    done.setdefault("far", []).append(table)
                    warnings.append(Issue(
                        Severity.WARNING, "W_FAR_FROM_ORIGIN",
                        f"'{table}' reaches {far / 1000:,.0f} km from Rhino's 0,0. Rhino shows and models "
                        "poorly that far out; the coordinates themselves stay exact.",
                        "If this is your site, use 'Place model on map' and keep the map positions: "
                        "that brings the model next to 0,0."))
                self._after_mapping(f"'{table}' was imported.")

        ok = self._link_action("Import shapefile", run)
        if not done["tables"]:
            return None
        failures = [] if ok else list(self._state.issues[-1:])
        sent = False
        if send:
            try:
                sent = self.push() is not None
            except ConfirmationRequired:  # other pending deletions: the user decides
                sent = False
        for issue in warnings + (failures if sent else []):
            self.report(issue)
        done["report"] = (f"Imported {', '.join(done['tables'])}: {done['features']:,} feature(s)."
                          + (" They are in Rhino." if sent else " Use Push to send them to Rhino."))
        skipped = [issue.message for issue in warnings if issue.code != "W_FAR_FROM_ORIGIN"]
        if skipped:
            done["report"] += "\nNot everything was imported:\n" + "\n".join(f"  {m}" for m in skipped[:20])
        done["problems"] = skipped
        if done.get("far"):
            done["report"] += (f" {', '.join(done['far'])} lies far from Rhino's 0,0; see the Issues list "
                               "for how to bring the model close.")
        if not ok:
            done["report"] += " Not every file could be imported; see the Issues list."
        self._set(link_summary=done["report"])
        return done

    def unlink_rhino_layer(self, rhino_path) -> bool:
        def run():
            self._need_link()
            count = self._links.unlink_layer(self._link, rhino_path)
            self._after_mapping(f"'{rhino_path}' was unlinked; {count} object(s) kept on both sides.")

        return self._link_action("Unlink a layer", run)

    def move_rhino_layer(self, old_path, new_path) -> bool:
        def run():
            self._need_link()
            count = self._links.move_layer(self._link, old_path, new_path)
            self._after_mapping(f"Linked to '{new_path}'; {count} Rhino object(s) moved there.")

        return self._link_action("Change the Rhino layer", run)

    def layers_changed(self, summary):
        """Layers were added by another interface."""
        self._after_mapping(summary)

    def _after_mapping(self, summary):
        if self._live is not None:
            self._live.request_rescan()
        self._remember("layers changed")
        self._set(link_summary=summary)

    def _pictures_follow(self, force=False):
        if self._link is None or not hasattr(self._link, "sync_scope"):
            return
        try:
            from .. import pictures

            if pictures.changed() or force:
                pictures.refresh(self._link)
        except Exception:
            log.debug("Pictures were not followed", exc_info=True)

    def _show_pictures(self):
        """Rhino's pictures appear in QGIS with their image, in the right place. Never a reason to fail a sync."""
        if self._link is None or not hasattr(self._link, "sync_scope"):
            return
        try:
            from .. import pictures

            pictures.refresh(self._link)
        except Exception:
            log.debug("Pictures were not shown", exc_info=True)

    # -- history -------------------------------------------------------------
    def _remember(self, action, result=None):
        """One line in the link's sync history. Never lets a failure reach the user's action."""
        self.changes += 1  # tells the interfaces that what they show may be out of date
        self._show_pictures()
        path = getattr(self._link, "path", None)
        if not path or not os.path.isfile(path):
            return
        try:
            applied = result.applied if result else 0
            conflicts = result.conflicts if result else 0
            problems = sum(i.severity is not Severity.INFO for i in result.issues) if result else 0
            linkstore.add_history(path, datetime.now().isoformat(sep=" ", timespec="seconds"), action,
                                  applied, conflicts, problems)
        except Exception:
            log.exception("Could not write the sync history")

    def history(self, limit=500):
        link = self._link
        path = getattr(link, "path", None)
        if not path or not os.path.isfile(path):
            return []
        try:
            return linkstore.history(path, limit)
        except Exception:
            log.exception("Could not read the sync history")
            return []

    def set_curve_accuracy(self, millimetres) -> bool:
        def run():
            self._need_link()
            count = self._links.set_curve_accuracy(self._link, millimetres)
            self._set(link_summary=f"Curve display updated: {count} curve(s) redrawn.")

        return self._link_action("Curve display accuracy", run)

    # -- arcs ------------------------------------------------------------------
    def arcify(self, where, tolerance_metres, apply=False):
        """Preview, or with ``apply`` turn the selected polylines into arcs."""
        report = self._read_from_link(
            "Arcify", lambda: ArcifyService(self._link).run(where, float(tolerance_metres), bool(apply)))
        if report is not None and report.applied:
            self._set(link_summary=report.text().split("\n")[0])
        return report

    # -- rasters -------------------------------------------------------------
    def raster(self, action, **args):
        """Sends rasters or pictures between QGIS and Rhino (see LinkFactory.raster).
        Returns the result with its "report", or None after reporting the problem."""
        found = []

        def run():
            if not self._state.is_running:
                raise HostError("W_NOT_RUNNING", "Rhino is not running.")
            self._need_link()
            with self._busy("Working on the raster"):
                if action == "heights_to_qgis" and self.progress is not None:
                    args.setdefault("report", getattr(self.progress, "step", None))
                found.append(self._links.raster(self._link, action, **args))
            self._set(link_summary=found[0]["report"])
            for problem in found[0].get("problems", ()):
                self.report(Issue(Severity.WARNING, "W_RASTER", problem))

        self._link_action("Raster", run)
        return found[0] if found else None

    # -- Grasshopper ---------------------------------------------------------
    def grasshopper(self):
        """The service for the open link; raises HostError when there is none."""
        if not self._state.is_running:
            raise HostError("W_NOT_RUNNING", "Rhino is not running.")
        self._need_link()
        if self._transferring:
            raise HostError("E_BUSY", "A transfer is running.")
        if self._gh is None or self._gh.link is not self._link:
            self._gh = GhService(self._link)
        return self._gh

    def bake(self, table, geometry, apply=False):
        """Geometry from Grasshopper into a linked layer's edit buffer."""
        report = self._read_from_link("Bake", lambda: bake(self.grasshopper(), self._link.rhino, table,
                                                           geometry, apply))
        if report is not None and report["applied"]:
            self._set(link_summary=f"{report['fit']} shape(s) baked into '{table}'. Push to send them to Rhino.")
        return report

    # -- live link -----------------------------------------------------------
    @property
    def live(self):
        return self._live

    def set_live(self, on: bool, direction: str = "", confirmed: bool = False) -> bool:
        """The interfaces show a preview and ask before switching on."""

        def run():
            self._need_link()
            if on:
                chosen = direction or self._state.live_direction
                if confirmed:   # the user saw the preview and agreed: the first comparison applies it
                    self._live.start(chosen, True)
                else:
                    self._live.start(chosen)
                self._set(link=LinkStatus.LIVE, live_direction=chosen, link_summary="Live.")
            else:
                self._live.pause()
                self._set(link=LinkStatus.PAUSED, link_summary="Paused. Changes are being remembered.")

        return self._link_action("Live link", run)

    def set_settle_seconds(self, seconds: float) -> None:
        self._settle_seconds = seconds
        if self._live is not None:
            self._live.settle_seconds = seconds

    def set_selection_sync(self, on: bool) -> None:
        if self._live is not None:
            self._live.sync_selection = on
        self._set(selection_sync=on)

    # -- the Rhino file, auto-save, directions -------------------------------
    def _check_saved_as(self) -> bool:
        """Pauses and asks when the Rhino file was saved under another name."""
        link = self._link
        if link is None or not hasattr(link, "saved_as"):
            return False
        try:
            current = link.saved_as()
        except Exception:
            return False
        if not current:
            return False
        if current != self._saved_as_reported:
            self._saved_as_reported = current
            if self._live is not None and self._live.running:
                self._live.pause()
                self._set(link=LinkStatus.PAUSED, link_summary="Paused: the Rhino file changed.")
            self.report(Issue(Severity.WARNING, "W_SAVED_AS",
                              f"The Rhino file is now '{current}', not '{link.settings.rhino_file}'.",
                              "Choose 'Use this file' to link the new file, or open the earlier one."))
        return True

    def saved_as_path(self) -> str:
        return self._saved_as_reported

    def use_this_rhino_file(self) -> bool:
        def run():
            self._need_link()
            self._link.remember_rhino_file()
            self._saved_as_reported = ""
            self.clear_issues()
            self._set(link_summary="The link now belongs to this Rhino file.")

        return self._link_action("Use this Rhino file", run)

    def set_all_layers(self, on: bool) -> bool:
        def run():
            self._need_link()
            self._link.set_all_layers(on)
            if self._live is not None:
                self._live.request_rescan()
            self._set(link_summary="Everything drawn in Rhino is synced." if on
                      else "Only the linked Rhino layers are synced.")

        return self._link_action("Sync every layer", run)

    def set_draw_by_height(self, on: bool) -> bool:
        def run():
            self._need_link()
            self._link.set_draw_by_height(on)
            self._set(link_summary="QGIS draws higher objects on top." if on
                      else "QGIS draws in the order of its layer list and features.")

        return self._link_action("Draw by height", run)

    def set_auto_commit(self, on: bool) -> bool:
        def run():
            self._need_link()
            self._link.set_auto_commit(on)

        return self._link_action("Auto-save", run)

    def set_downsample_pictures(self, on: bool) -> bool:
        def run():
            self._need_link()
            self._link.set_downsample_pictures(on)
            self._pictures_follow(force=True)

        return self._link_action("Picture size", run)

    def set_layer_direction(self, table: str, direction: str) -> bool:
        def run():
            self._need_link()
            self._link.set_layer_direction(table, direction)
            if self._live is not None:
                self._live.request_rescan()
            self._set(link_summary=f"'{table}': direction updated.")

        return self._link_action("Layer direction", run)

    def tick(self) -> None:
        """Called by a timer on the main thread."""
        if not self._transferring:
            now = self._clock()
            if now - self._checked_file_at >= 1.0:
                self._checked_file_at = now
                self._check_saved_as()
            if now - getattr(self, "_pictures_at", 0.0) >= 1.0:   # a picture changed in Rhino is changed in QGIS too
                self._pictures_at = now
                self._pictures_follow()
        if self._transferring or self._live is None or not self._live.running:
            return  # a progress window runs the event loop: never sync inside a sync
        try:
            busy = self._link.qgis.busy() or self._link.rhino.busy()
        except Exception as error:  # e.g. a linked layer was removed
            log.exception("The live link cannot continue")
            self._live.pause()
            self._on_live("error", str(error))
            return
        if getattr(self._live, "comparing_everything", False) and not busy:
            with self._busy():  # a whole comparison of a large model takes seconds
                self._live.tick(busy)
        else:
            self._live.tick(busy)

    def _on_live(self, kind, payload) -> None:
        if kind == "synced" and (payload.applied or payload.conflicts):
            self._remember("Live", payload)
        if kind == "synced":
            self._merge_conflicts(payload)
            for issue in payload.issues:
                if issue not in self._state.issues:
                    self.report(issue)
            if payload.applied or payload.issues or payload.conflict_list:
                self._set(link_summary=describe_result("Live", payload))
        elif kind == "paused":
            self._set(link=LinkStatus.PAUSED, link_summary="Paused. " + payload)
            self.report(Issue(Severity.WARNING, "W_LIVE_PAUSED", payload,
                              "Go live again and confirm the preview, or use Pull / Push to choose a direction yourself."))
        else:
            self._set(link=LinkStatus.ERROR, link_summary="Live link stopped: " + payload)
            self.report(Issue(Severity.ERROR, "E_LIVE", payload, "Fix the problem, then go live again."))

    def _merge_conflicts(self, result) -> None:
        if result.scope is None:
            kept = []
        else:
            kept = [item for item in self._state.conflicts if item[0].uuid not in result.scope]
        found = self._link.describe_conflicts(result.conflict_list) if result.conflict_list else []
        merged = tuple(kept + found)
        if merged != self._state.conflicts:
            self._set(conflicts=merged)

    def refresh_conflicts(self):
        def run():
            self._need_link()
            self._set(conflicts=tuple(self._link.describe_conflicts(self._link.conflicts())))

        self._link_action("List conflicts", run)
        return self._state.conflicts

    def resolve_conflict(self, conflict, choice: str) -> bool:
        def run():
            self._need_link()
            result = self._link.resolve(conflict, choice)
            for issue in result.issues:
                self.report(issue)
            self._set(conflicts=tuple(self._link.describe_conflicts(self._link.conflicts())),
                      link_summary=f"Conflict resolved: {choice}.")

        return self._link_action("Resolve conflict", run)

    # -- attribute list ------------------------------------------------------
    def attribute_rows(self):
        return self._attribute_action("Attribute list", lambda service: service.rows(), [])

    def attribute_preview(self, action, **args):
        return self._attribute_action("Preview change", lambda s: s.preview(action, **args), None)

    def attribute_apply(self, action, **args) -> bool:
        def run(service):
            change = service.apply(action, **args)
            self._set(link_summary=change.summary)
            return True

        return self._attribute_action("Change attributes", run, False)

    def waiting_fields(self):
        """Names of new QGIS fields that Rhino does not receive yet."""
        if self._link is None or (self._transferring and not self._busy_depth):
            return []
        try:
            return [(a.table, a.field) for a in AttributeService(self._link).waiting_fields()]
        except Exception:
            log.exception("Could not look for new fields")
            return []

    def send_new_fields(self) -> int:
        found = []

        def run():
            self._need_link()
            found.append(AttributeService(self._link).send_fields())
            if self._live is not None:
                self._live.request_rescan()

        self._link_action("Send new fields to Rhino", run)
        return found[0] if found else 0

    def approve_all_attributes(self) -> int:
        def run(service):
            count = service.approve_all()
            self._set(link_summary=f"Approved {count} attribute(s).")
            return count

        return self._attribute_action("Approve attributes", run, 0)

    def export_attributes(self, path, values=False) -> bool:
        def run(service):
            (service.export_values if values else service.export_list)(path)
            self._set(link_summary=f"Exported to {path}")
            return True

        return self._attribute_action("Export", run, False)

    def set_new_key_policy(self, policy) -> bool:
        def run(service):
            service.link.set_new_key_policy(policy)
            return True

        return self._attribute_action("Change policy", run, False)

    def _attribute_action(self, name, action, failed):
        found = []

        def run():
            self._need_link()
            with self._busy("Reading the attribute list"):
                found.append(action(AttributeService(self._link)))

        self._link_action(name, run)
        return found[0] if found else failed

    def preview(self):
        """Returns the Plan, or None if it could not be made."""
        found = []

        def run():
            self._need_link()
            with self._busy("Comparing"):
                plan = self._link.preview()
            found.append(plan)
            self._set(link_summary=describe_plan(plan))

        self._link_action("Preview", run)
        return found[0] if found else None

    def push(self, confirmed=False):
        return self._transfer("Push to Rhino", "push", confirmed)

    def pull(self, confirmed=False):
        return self._transfer("Pull from Rhino", "pull", confirmed)

    def _transfer(self, name, method, confirmed):
        """Returns the SyncResult, or None on failure. Raises ConfirmationRequired."""
        found, needs = [], []

        def run():
            self._need_link()
            try:
                if self._transferring:
                    raise HostError("E_BUSY", "A transfer is already running.")
                transfer = getattr(self._link, method)
                with self._busy():
                    result = transfer(confirmed, progress=self.progress) if self.progress else transfer(confirmed)
            except ConfirmationRequired as request:
                needs.append(request)
                return
            found.append(result)
            self._remember(name, result)
            self.clear_issues()
            for issue in result.issues:
                self.report(issue)
            self._set(link_summary=describe_result(name, result))
            log.info("%s", self._state.link_summary)

        self._link_action(name, run)
        if needs:
            raise needs[0]
        return found[0] if found else None

    def unsaved_work(self) -> List[str]:
        """Descriptions of Rhino-side work that would be lost on exit."""
        if not self._state.is_running:
            return []
        try:
            return self._host.unsaved_work()
        except Exception:
            log.exception("Could not check for unsaved work")
            return ["Rhino state could not be checked"]
