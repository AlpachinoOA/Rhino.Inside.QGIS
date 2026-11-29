"""Checks run before anything .NET is loaded (docs/02-ARCHITECTURE.md, Preflight)."""
import os
import sys
from typing import Callable, List, NamedTuple, Optional

from ..app.controller import HostError

RHINO_REGISTRY_KEY = r"SOFTWARE\McNeel\Rhinoceros\8.0\Install"
RESOLVER_NAME = "Rhino.Inside_v8_net8.0.dll"


class Check(NamedTuple):
    name: str
    ok: bool
    detail: str
    code: str = ""
    suggested_action: str = ""


def registry_rhino_system() -> Optional[str]:
    try:
        import winreg

        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, RHINO_REGISTRY_KEY) as key:
            return winreg.QueryValueEx(key, "Path")[0]
    except (ImportError, OSError):
        return None


def find_rhino_system(user_path: str = "", environ=None,
                      registry: Callable[[], Optional[str]] = registry_rhino_system) -> Optional[str]:
    """A user setting or environment override is used as given, even if wrong,
    so that a mistake is reported instead of silently replaced."""
    environ = os.environ if environ is None else environ
    chosen = user_path or environ.get("RQ_RHINO_SYSTEM") or registry()
    return os.path.normpath(chosen) if chosen else None


def find_vendor(plugin_dir: str) -> Optional[str]:
    """``vendor`` inside an installed plugin, or the repository's vendor/site."""
    for candidate in (os.path.join(plugin_dir, "vendor"),
                      os.path.join(os.path.dirname(plugin_dir), "vendor", "site")):
        if os.path.isfile(os.path.join(candidate, "rhinoinside", RESOLVER_NAME)):
            return candidate
    return None


def run_preflight(rhino_system: Optional[str], vendor: Optional[str], platform: str = sys.platform,
                  is_64bit: bool = sys.maxsize > 2**32, modules=None) -> List[Check]:
    modules = sys.modules if modules is None else modules
    supported = platform == "win32" and is_64bit
    has_rhino = bool(rhino_system) and os.path.isfile(os.path.join(rhino_system, "RhinoCommon.dll"))
    return [
        Check("Windows 64-bit", supported, platform, "E_PLATFORM", "Use 64-bit Windows."),
        Check("Rhino 8", has_rhino, rhino_system or "not found", "E_RHINO_PATH",
              "Install Rhino 8, or choose its System folder in the Rhino.Inside panel."),
        Check("Bundled dependencies", vendor is not None, vendor or "not found", "E_DEPENDENCY",
              "Reinstall the plugin from its ZIP."),
        Check("No other .NET bridge loaded", "clr" not in modules,
              "clear" if "clr" not in modules else "pythonnet already loaded", "E_CLR_LOADED",
              "Disable the other plugin that uses .NET, then restart QGIS."),
    ]


def require(checks: List[Check]) -> None:
    for check in checks:
        if not check.ok:
            raise HostError(check.code, f"{check.name}: {check.detail}", check.suggested_action)
