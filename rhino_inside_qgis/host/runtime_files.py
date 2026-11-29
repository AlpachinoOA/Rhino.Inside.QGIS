"""Binaries are loaded from copies outside the plugin folder (R-65).

Windows locks a loaded DLL until QGIS exits. If it were inside the plugin folder,
upgrading or uninstalling the plugin while Rhino runs would half fail.
"""
import hashlib
import logging
import os
import shutil

log = logging.getLogger(__name__)
SKIP = {"__pycache__"}


def _files(source):
    if os.path.isfile(source):
        yield os.path.basename(source), source
        return
    for root, folders, names in os.walk(source):
        folders[:] = sorted(f for f in folders if f not in SKIP)
        for name in sorted(names):
            path = os.path.join(root, name)
            yield os.path.relpath(path, source), path


def digest(source) -> str:
    total = hashlib.sha256()
    for relative, path in _files(source):
        total.update(relative.replace(os.sep, "/").encode("utf-8") + b"\0")
        with open(path, "rb") as handle:
            total.update(hashlib.sha256(handle.read()).digest())
    return total.hexdigest()[:16]


def stage(source: str, root: str) -> str:
    """Copies a file or folder to ``root/<content id>/`` and returns the copy's path.
    Identical content is copied once. Unused older copies are removed."""
    identity = digest(source)
    folder = os.path.join(root, identity)
    if not os.path.isdir(folder):
        temporary = folder + ".partial"
        shutil.rmtree(temporary, ignore_errors=True)
        for relative, path in _files(source):
            target = os.path.join(temporary, relative)
            os.makedirs(os.path.dirname(target), exist_ok=True)
            shutil.copy2(path, target)
        os.replace(temporary, folder)  # a half-made copy is never used
    prune(root, keep=identity)
    return os.path.join(folder, os.path.basename(source)) if os.path.isfile(source) else folder


def prune(root: str, keep: str) -> None:
    for name in os.listdir(root):
        if name == keep:
            continue
        path = os.path.join(root, name)
        doomed = path + ".old" if not name.endswith(".old") else path
        try:
            os.replace(path, doomed)  # fails while any file inside is loaded
        except OSError:
            continue
        shutil.rmtree(doomed, ignore_errors=True)


def stage_stable(files, folder: str) -> None:
    """Copies files to a fixed place, for a plug-in whose path Rhino remembers.
    A file that is currently loaded keeps its old copy until the next session."""
    os.makedirs(folder, exist_ok=True)
    for path in files:
        if os.path.isfile(path):
            target = os.path.join(folder, os.path.basename(path))
            try:
                shutil.copy2(path, target)
            except PermissionError:
                log.info("%s is in use; the new version applies after a restart", os.path.basename(path))
