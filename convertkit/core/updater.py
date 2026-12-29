"""Offline-safe, SHA-256-verified self-updater backed by a static JSON manifest."""

from __future__ import annotations

import hashlib
import json
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

from convertkit import __version__

DEFAULT_UPDATE_MANIFEST_URL = (
    "https://github.com/lavjeetrai/convertkit/releases/latest/download/latest.json"
)


@dataclass(frozen=True)
class UpdateInfo:
    """Metadata describing an available ConvertKit release."""

    version: str
    installer_url: str
    sha256: str
    release_notes: str = ""


def parse_version(version_str: str) -> tuple[int, ...]:
    """Parse a semantic version string like '1.2.3' or 'v1.2.3' into an integer tuple."""
    cleaned = version_str.strip().lstrip("vV")
    parts: list[int] = []
    for segment in cleaned.split("."):
        digits = "".join(ch for ch in segment if ch.isdigit())
        parts.append(int(digits) if digits else 0)
    return tuple(parts)


def is_newer_version(remote_version: str, current_version: str = __version__) -> bool:
    """Return True if `remote_version` is strictly newer than `current_version`."""
    r = parse_version(remote_version)
    c = parse_version(current_version)
    max_len = max(len(r), len(c))
    return r + (0,) * (max_len - len(r)) > c + (0,) * (max_len - len(c))


def _validate_https_url(url: str) -> None:
    """Ensure update URLs strictly use HTTPS with a non-empty host."""
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or not parsed.netloc:
        raise RuntimeError("Refusing insecure non-HTTPS update URL.")


class _HttpsOnlyRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Apply the HTTPS policy before following a redirect."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        _validate_https_url(newurl)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


_UPDATE_OPENER = urllib.request.build_opener(_HttpsOnlyRedirectHandler)


def check_for_update(
    manifest_url: str = DEFAULT_UPDATE_MANIFEST_URL,
    timeout_sec: float = 5.0,
) -> UpdateInfo | None:
    """Fetch `latest.json` and return UpdateInfo if a newer version exists, else None."""
    if "YOUR_USERNAME" in manifest_url:
        raise RuntimeError(
            "Update URL is not configured yet. Replace 'YOUR_USERNAME' in "
            "convertkit/core/updater.py with your GitHub repository before checking for updates."
        )

    _validate_https_url(manifest_url)

    req = urllib.request.Request(
        manifest_url,
        headers={"User-Agent": f"ConvertKit/{__version__}"},
    )
    try:
        with _UPDATE_OPENER.open(req, timeout=timeout_sec) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise RuntimeError(f"Could not check for updates: {exc}") from exc

    version = str(data.get("version", "")).strip()
    installer_url = str(data.get("installer_url", "")).strip()
    sha256 = str(data.get("sha256", "")).strip().lower()
    notes = str(data.get("release_notes", "")).strip()

    if not version or not installer_url or len(sha256) != 64:
        raise RuntimeError(
            "Update manifest is missing required fields (version, installer_url, sha256)."
        )

    _validate_https_url(installer_url)

    if not is_newer_version(version):
        return None

    return UpdateInfo(
        version=version,
        installer_url=installer_url,
        sha256=sha256,
        release_notes=notes,
    )


def download_and_verify_installer(
    info: UpdateInfo,
    progress_cb: Callable[[int, int], None] | None = None,
) -> Path:
    """Download the update installer to %TEMP% and verify its SHA-256 checksum."""
    update_dir = Path(tempfile.gettempdir()) / "ConvertKitUpdate"
    update_dir.mkdir(parents=True, exist_ok=True)
    target_path = update_dir / f"ConvertKit-Setup-{info.version}.exe"

    _validate_https_url(info.installer_url)

    req = urllib.request.Request(
        info.installer_url,
        headers={"User-Agent": f"ConvertKit/{__version__}"},
    )
    hasher = hashlib.sha256()

    try:
        with _UPDATE_OPENER.open(req, timeout=30.0) as resp, target_path.open("wb") as fh:
            total = int(resp.headers.get("Content-Length") or 0)
            downloaded = 0
            while True:
                chunk = resp.read(65536)
                if not chunk:
                    break
                fh.write(chunk)
                hasher.update(chunk)
                downloaded += len(chunk)
                if progress_cb is not None:
                    progress_cb(downloaded, total)
    except Exception as exc:
        target_path.unlink(missing_ok=True)
        raise RuntimeError(f"Failed to download update: {exc}") from exc

    actual_sha256 = hasher.hexdigest().lower()
    if actual_sha256 != info.sha256:
        target_path.unlink(missing_ok=True)
        raise RuntimeError(
            "Security check failed: downloaded installer SHA-256 checksum does not match."
        )

    return target_path


def launch_installer_and_upgrade(installer_path: Path) -> None:
    """Launch the verified Inno Setup installer for an in-place upgrade."""
    if sys.platform != "win32":
        raise RuntimeError("Installer upgrades are only supported on Windows.")

    subprocess.Popen(
        [
            str(installer_path),
            "/SILENT",
            "/NORESTART",
            "/CLOSEAPPLICATIONS",
            "/RESTARTAPPLICATIONS",
        ],
        close_fds=True,
    )
