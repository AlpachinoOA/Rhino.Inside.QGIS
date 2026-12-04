"""Looks for a newer release and brings its setup program, with Python's own standard library.

Nothing about the user or the project is sent: a plain request for the public 'latest release' page,
which tells GitHub the computer's address and nothing else. It never runs on its own: the user's
click starts a download, and the downloaded file is checked against GitHub's SHA-256 first.
"""
import json
import logging
import os
import subprocess
import tempfile
import time
import urllib.request
from typing import Callable, Optional

from ..core import updates

log = logging.getLogger(__name__)
AGENT = "RhinoInsideQGIS-Updater"
DETACHED = 0x00000008 | 0x00000200  # DETACHED_PROCESS | CREATE_NEW_PROCESS_GROUP


class UpdateError(Exception):
    pass


def check(current: str, url: str = updates.LATEST_RELEASE, timeout: float = 8.0) -> Optional[updates.Release]:
    """The newer release, or None when there is none or GitHub could not be reached."""
    try:
        request = urllib.request.Request(url, headers={"User-Agent": AGENT, "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(request, timeout=timeout) as reply:
            payload = json.loads(reply.read(2_000_000).decode("utf-8"))
    except Exception as error:  # offline, private repository, rate limit, a changed format: all just "no news"
        log.info("Update check: %s", error)
        return None
    return updates.parse_release(payload, current)


def download(release: updates.Release, folder: str = "", progress: Optional[Callable[[int, int], None]] = None,
             cancelled: Callable[[], bool] = lambda: False) -> str:
    """The setup program, saved and verified. Raises UpdateError, leaving nothing behind."""
    if not updates.trusted_url(release.url):
        raise UpdateError("The download address is not one of GitHub's.")
    folder = folder or tempfile.mkdtemp(prefix="rhino-inside-qgis-update-")
    target = os.path.join(folder, release.file_name)
    partial = target + ".partial"
    try:
        request = urllib.request.Request(release.url, headers={"User-Agent": AGENT})
        with urllib.request.urlopen(request, timeout=20) as reply, open(partial, "wb") as out:
            done = 0
            while True:
                block = reply.read(1 << 16)
                if not block:
                    break
                done += len(block)
                if done > release.size:
                    raise UpdateError("The download is larger than GitHub says.")
                out.write(block)
                if progress:
                    progress(done, release.size)
                if cancelled():
                    raise UpdateError("Cancelled.")
        if not updates.matches(partial, release):
            raise UpdateError("The downloaded file does not match GitHub's checksum, so it was not used.")
        os.replace(partial, target)
        return target
    except UpdateError:
        _discard(partial)
        raise
    except Exception as error:
        _discard(partial)
        raise UpdateError(f"The download failed: {error}")


def _discard(path: str) -> None:
    try:
        os.remove(path)
    except OSError:
        pass


def launch_setup(path: str, wait_for_pid: int) -> None:
    """Starts the setup program on its own. It waits for this process to end, then continues."""
    subprocess.Popen([path, f"/wait-for-pid={wait_for_pid}", "/no-update-check"], close_fds=True, creationflags=DETACHED)


class Checker:
    """Checks at most once a day, in a thread, and remembers the answer."""

    INTERVAL = 24 * 3600

    def __init__(self, current: str, now: Callable[[], float] = time.time):
        self.current, self._now = current, now
        self.release: Optional[updates.Release] = None
        self.checked: Optional[float] = None
        self.running = False

    def due(self) -> bool:
        return not self.running and (self.checked is None or self._now() - self.checked >= self.INTERVAL)

    def run(self, url: str = updates.LATEST_RELEASE) -> Optional[updates.Release]:
        self.running = True
        try:
            self.release = check(self.current, url)
            self.checked = self._now()
            return self.release
        finally:
            self.running = False
