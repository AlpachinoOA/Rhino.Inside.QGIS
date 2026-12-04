"""Finding and checking a newer release (docs/10-INSTALLER.md, Updates). No network and no Qt here.

Only the setup program of a release is ever offered, only from GitHub's own hosts over https, and
only when GitHub names its SHA-256: a file that does not match is never run.
"""
import hashlib
import re
from dataclasses import dataclass
from typing import Optional, Tuple
from urllib.parse import urlparse

LATEST_RELEASE = "https://api.github.com/repos/AlpachinoOA/Rhino.Inside.QGIS/releases/latest"
TRUSTED_HOSTS = ("github.com", "api.github.com", "objects.githubusercontent.com", "release-assets.githubusercontent.com")
ASSET = re.compile(r"^RhinoInsideQGIS-Setup-(\d+(?:\.\d+){1,3})\.exe$")
DIGEST = re.compile(r"^sha256:([0-9a-fA-F]{64})$")
MAXIMUM_SIZE = 200 * 1024 * 1024  # a setup program is a few megabytes; anything huge is not one


@dataclass(frozen=True)
class Release:
    version: str
    page: str  # the release's web page
    file_name: str
    url: str
    sha256: str
    size: int
    notes: str = ""


def parse_version(text) -> Optional[Tuple[int, ...]]:
    """(0, 2, 1) from 'v0.2.1' or '0.2.1-beta' (the suffix is dropped), or None."""
    match = re.match(r"^\s*v?(\d+(?:\.\d+){0,3})", str(text or ""))
    return tuple(int(part) for part in match.group(1).split(".")) if match else None


def is_newer(latest, current) -> bool:
    a, b = parse_version(latest), parse_version(current)
    if a is None or b is None:
        return False
    width = max(len(a), len(b))
    return a + (0,) * (width - len(a)) > b + (0,) * (width - len(b))


def trusted_url(url: str, extra_hosts=()) -> bool:
    parts = urlparse(str(url))
    return parts.scheme == "https" and (parts.hostname or "").lower() in TRUSTED_HOSTS + tuple(extra_hosts)


def parse_release(payload, current: str, extra_hosts=()) -> Optional[Release]:
    """The newer release's setup program from GitHub's 'latest release' answer, or None when there is
    nothing newer, or the answer is not something safe to offer."""
    if not isinstance(payload, dict) or payload.get("draft") or payload.get("prerelease"):
        return None
    version = str(payload.get("tag_name") or "").lstrip("vV")
    if not is_newer(version, current):
        return None
    for asset in payload.get("assets") or []:
        if not isinstance(asset, dict):
            continue
        name, url = str(asset.get("name") or ""), str(asset.get("browser_download_url") or "")
        found, digest = ASSET.match(name), DIGEST.match(str(asset.get("digest") or ""))
        size = asset.get("size")
        if not (found and digest and isinstance(size, int) and 0 < size <= MAXIMUM_SIZE and trusted_url(url, extra_hosts)):
            continue
        if parse_version(found.group(1)) != parse_version(version):
            continue
        page = str(payload.get("html_url") or "")
        return Release(version, page if trusted_url(page) else "", name, url, digest.group(1).lower(), size,
                       str(payload.get("body") or "")[:4000])
    return None


def sha256_of(path: str) -> str:
    total = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            total.update(block)
    return total.hexdigest()


def matches(path: str, release: Release) -> bool:
    """The downloaded file is the one GitHub described: its size and its SHA-256."""
    import os

    return os.path.getsize(path) == release.size and sha256_of(path) == release.sha256
