"""Checks run before anything .NET is loaded (docs/02-ARCHITECTURE.md, Preflight)."""
import os
import sys
from typing import Callable, List, NamedTuple, Optional

from ..app.controller import HostError

RHINO_REGISTRY_KEY = r"SOFTWARE\McNeel\Rhinoceros\8.0\Install"
RESOLVER_NAME = "Rhino.Inside_v8_net8.0.dll"
MINIMUM_RHINO = (8, 12)  # the RhinoCommon release the plugins are compiled against
BUNDLED_PYTHON = (3, 12)  # the compiled files in vendor/ are for this Python


class Check(NamedTuple):
    name: str
    ok: bool
    detail: str
    code: str = ""
    suggested_action: str = ""


def registry_rhino_system() -> Optional[str]:
    try:
        import winreg

        for root in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):  # per machine, or per user
            try:
                with winreg.OpenKey(root, RHINO_REGISTRY_KEY) as key:
                    return winreg.QueryValueEx(key, "Path")[0]
            except OSError:
                continue
    except ImportError:
        pass
    return None


def file_version(path: str) -> Optional[tuple]:
    """(major, minor, build, revision) of a Windows file, or None when it cannot be read."""
    try:
        import ctypes
        from ctypes import wintypes

        version = ctypes.windll.version
        size = version.GetFileVersionInfoSizeW(path, None)
        if not size:
            return None
        data = ctypes.create_string_buffer(size)
        if not version.GetFileVersionInfoW(path, 0, size, data):
            return None
        pointer, length = ctypes.c_void_p(), wintypes.UINT()
        if not version.VerQueryValueW(data, "\\", ctypes.byref(pointer), ctypes.byref(length)) or length.value < 52:
            return None
        info = ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD * 13)).contents
        ms, ls = info[2], info[3]
        return ms >> 16, ms & 0xFFFF, ls >> 16, ls & 0xFFFF
    except (ImportError, AttributeError, OSError, ValueError):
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
                  is_64bit: bool = sys.maxsize > 2**32, modules=None, python=None,
                  rhino_version="read") -> List[Check]:
    modules = sys.modules if modules is None else modules
    python = tuple(sys.version_info[:2]) if python is None else tuple(python)
    supported = platform == "win32" and is_64bit
    has_rhino = bool(rhino_system) and os.path.isfile(os.path.join(rhino_system, "RhinoCommon.dll"))
    if rhino_version == "read":
        rhino_version = file_version(os.path.join(rhino_system, "RhinoCommon.dll")) if has_rhino else None
    # an unreadable version is not a reason to refuse: Rhino itself decides when it starts
    new_enough = rhino_version is None or tuple(rhino_version[:2]) >= MINIMUM_RHINO
    found = ".".join(str(n) for n in rhino_version[:3]) if rhino_version else "unknown"
    return [
        Check("Windows 64-bit", supported, platform, "E_PLATFORM", "Use 64-bit Windows."),
        Check(f"Python {BUNDLED_PYTHON[0]}.{BUNDLED_PYTHON[1]} in QGIS", python == BUNDLED_PYTHON,
              f"this QGIS runs Python {python[0]}.{python[1]}", "E_PYTHON",
              f"This plugin's bundled files are for Python {BUNDLED_PYTHON[0]}.{BUNDLED_PYTHON[1]}, "
              "which QGIS 3.40 uses. Use QGIS 3.40 LTR."),
        Check("Rhino 8", has_rhino, rhino_system or "not found", "E_RHINO_PATH",
              "Install Rhino 8, or choose its System folder in the Rhino.Inside panel."),
        Check(f"Rhino {MINIMUM_RHINO[0]}.{MINIMUM_RHINO[1]} or newer", new_enough or not has_rhino, f"found Rhino {found}",
              "E_RHINO_VERSION", f"Update Rhino 8 to service release {MINIMUM_RHINO[0]}.{MINIMUM_RHINO[1]} or newer."),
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
