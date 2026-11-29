"""A support bundle (R-63). It holds no attribute values, geometry or full paths."""
import json
import os
import platform
import zipfile


def _scrub(text: str) -> str:
    """Removes the user's profile folder from paths in log lines."""
    home = os.path.expanduser("~")
    for form in (home, home.replace("\\", "/"), home.replace("\\", "\\\\")):
        if len(form) > 3:
            text = text.replace(form, "~")
    return text


def summary(controller, versions=None) -> dict:
    state = controller.state
    link = controller.link
    data = {
        "versions": dict(versions or {}, python=platform.python_version(), system=platform.platform()),
        "rhino": state.rhino.value, "rhino_version": state.rhino_version, "error_code": state.error_code,
        "link_status": state.link.value,
        # issue codes and identities only: messages can quote attribute values
        "issues": [{"severity": i.severity.value, "code": i.code, "uuid": i.uuid} for i in state.issues],
        "conflicts": [{"kind": c.kind, "uuid": c.uuid} for c, _ in state.conflicts],
    }
    if link is not None and getattr(link, "settings", None) is not None:
        settings = link.settings
        data["link"] = {"rotation": settings.rotation, "crs": settings.crs[:200], "vertical_crs": settings.vertical_crs[:200],
                        "height_scale": settings.z_unit_scale, "unit_scale": settings.unit_scale, "rhino_units": settings.rhino_units,
                        "proxy_mode": settings.proxy_mode, "quality": settings.quality,
                        "new_keys": settings.new_keys, "layers": len(link.layers),
                        "linked_objects": len(link.state.baselines)}
    return data


def export(path, controller, log_file="", versions=None) -> str:
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as archive:
        archive.writestr("summary.json", json.dumps(summary(controller, versions), indent=2))
        if log_file and os.path.isfile(log_file):
            with open(log_file, encoding="utf-8", errors="replace") as handle:
                lines = handle.read().splitlines()[-2000:]
            archive.writestr("plugin.log", _scrub("\n".join(lines)))
    return path
