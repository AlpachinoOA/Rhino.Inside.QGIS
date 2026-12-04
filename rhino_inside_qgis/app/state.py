"""Application state shown identically by the QGIS and Rhino interfaces (docs/06-UI.md)."""
from dataclasses import dataclass
from enum import Enum
from typing import Tuple

from ..core.model import Issue


class RhinoStatus(str, Enum):
    NOT_STARTED = "not_started"
    STARTING = "starting"
    RUNNING = "running"
    FAILED = "failed"
    RESTART_REQUIRED = "restart_required"
    STOPPED = "stopped"


class LinkStatus(str, Enum):
    NONE = "none"
    LIVE = "live"
    PAUSED = "paused"
    MANUAL = "manual"
    ERROR = "error"


RHINO_LABELS = {
    RhinoStatus.NOT_STARTED: "Not started",
    RhinoStatus.STARTING: "Starting…",
    RhinoStatus.RUNNING: "Running",
    RhinoStatus.FAILED: "Failed",
    RhinoStatus.RESTART_REQUIRED: "Failed — restart QGIS",
    RhinoStatus.STOPPED: "Stopped — restart QGIS",
}

LINK_LABELS = {
    LinkStatus.NONE: "No link",
    LinkStatus.LIVE: "Live",
    LinkStatus.PAUSED: "Paused",
    LinkStatus.MANUAL: "Manual",
    LinkStatus.ERROR: "Error",
}


@dataclass(frozen=True)
class AppState:
    rhino: RhinoStatus = RhinoStatus.NOT_STARTED
    rhino_version: str = ""
    error_code: str = ""
    error_message: str = ""
    link: LinkStatus = LinkStatus.NONE
    link_name: str = ""
    link_summary: str = ""
    conflicts: Tuple = ()
    live_direction: str = "both"
    selection_sync: bool = True
    issues: Tuple[Issue, ...] = ()

    @property
    def can_start(self) -> bool:
        return self.rhino in (RhinoStatus.NOT_STARTED, RhinoStatus.FAILED)

    @property
    def is_running(self) -> bool:
        return self.rhino is RhinoStatus.RUNNING

    @property
    def rhino_text(self) -> str:
        text = RHINO_LABELS[self.rhino]
        if self.rhino is RhinoStatus.RUNNING and self.rhino_version:
            return f"{text} ({self.rhino_version})"
        if self.error_code:
            return f"{text} [{self.error_code}]"
        return text

    @property
    def next_step(self) -> str:
        """What to do now, in a sentence, for whoever opens the panel for the first time."""
        if self.rhino is RhinoStatus.STARTING:
            return "Rhino is starting. This takes a moment."
        if self.rhino in (RhinoStatus.RESTART_REQUIRED, RhinoStatus.STOPPED):
            return "Close QGIS and open it again to use Rhino."
        if self.rhino is RhinoStatus.FAILED:
            return "Rhino did not start. Read the message below, fix it, then press Start Rhino."
        if self.rhino is RhinoStatus.NOT_STARTED:
            return "Next: press Start Rhino (Session tab)."
        if self.link is LinkStatus.NONE:
            return "Next: make a link. On the Link tab choose New link, or open one you made before."
        if self.link is LinkStatus.ERROR:
            return "The link has a problem. See the Problems tab."
        if self.link is LinkStatus.PAUSED:
            return "Live sync is paused. Press Go live on the Link tab to carry on."
        if self.link is LinkStatus.MANUAL:
            return "Next: press Go live on the Link tab, or use Pull and Push to move changes yourself."
        return "Live: draw in Rhino or edit in QGIS and the other side follows. Anything left behind is on the Problems tab."

    @property
    def link_text(self) -> str:
        label = LINK_LABELS[self.link]
        return f"{label}: {self.link_name}" if self.link_name else label
