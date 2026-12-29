"""Headless GitHub Releases update checker for CarbonDock (stdlib-only, zero Qt imports)."""

from __future__ import annotations

from dataclasses import dataclass
import json
import re
import urllib.error
import urllib.request

from carbondock import __version__

GITHUB_REPO = "IbraHepishy/CarbonDock"
GITHUB_RELEASES_API = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
GITHUB_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"

_SEMVER_RE = re.compile(r"(\d+)")


@dataclass(frozen=True)
class UpdateCheckResult:
    """Structured result returned by ``check_for_github_update``."""

    current_version: str
    latest_version: str = ""
    update_available: bool = False
    release_url: str = GITHUB_RELEASES_URL
    release_name: str = ""
    release_notes: str = ""
    published_at: str = ""
    error: str = ""


def parse_semver(tag: str) -> tuple[int, ...]:
    """Extract numeric version components from a tag such as ``v1.3.0`` or ``1.4.2``."""
    raw = str(tag or "").strip().lstrip("vV")
    nums = [int(m) for m in _SEMVER_RE.findall(raw.split("-", 1)[0])]
    return tuple(nums) if nums else (0,)


def is_newer_version(latest: str, current: str) -> bool:
    """Return True if ``latest`` is strictly newer than ``current``."""
    a = parse_semver(latest)
    b = parse_semver(current)
    width = max(len(a), len(b))
    a_pad = a + (0,) * (width - len(a))
    b_pad = b + (0,) * (width - len(b))
    return a_pad > b_pad


def check_for_github_update(
    current_version: str = __version__,
    *,
    timeout: float = 5.0,
    api_url: str = GITHUB_RELEASES_API,
) -> UpdateCheckResult:
    """Query GitHub latest release API; never raises on network/parse failures."""
    cur = str(current_version or __version__).strip().lstrip("vV")
    req = urllib.request.Request(
        api_url,
        headers={
            "Accept": "application/vnd.github+json",
            "User-Agent": f"CarbonDock/{cur}",
        },
    )
    try:
        with urllib.request.urlopen(req, timeout=float(timeout)) as resp:
            payload = json.loads(resp.read().decode("utf-8", errors="replace"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError, json.JSONDecodeError) as exc:
        return UpdateCheckResult(
            current_version=cur,
            release_url=GITHUB_RELEASES_URL,
            error=str(exc),
        )

    if not isinstance(payload, dict):
        return UpdateCheckResult(
            current_version=cur,
            release_url=GITHUB_RELEASES_URL,
            error="Unexpected response format from GitHub API.",
        )

    tag = str(payload.get("tag_name") or "").strip()
    latest = tag.lstrip("vV")
    if not latest:
        return UpdateCheckResult(
            current_version=cur,
            release_url=str(payload.get("html_url") or GITHUB_RELEASES_URL),
            error="Latest GitHub release had no tag_name.",
        )

    return UpdateCheckResult(
        current_version=cur,
        latest_version=latest,
        update_available=is_newer_version(latest, cur),
        release_url=str(payload.get("html_url") or GITHUB_RELEASES_URL),
        release_name=str(payload.get("name") or tag),
        release_notes=str(payload.get("body") or ""),
        published_at=str(payload.get("published_at") or ""),
    )
