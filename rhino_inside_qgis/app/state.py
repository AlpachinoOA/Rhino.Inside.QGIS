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
    def link_text(self) -> str:
        label = LINK_LABELS[self.link]
        return f"{label}: {self.link_name}" if self.link_name else label
