# NeoMidra - Steam game setup and manifest tool
# Copyright (c) 2025-2026 Midrag (https://github.com/Midrags)
#
# This file is part of NeoMidra.
#
# NeoMidra is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# NeoMidra is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE.  See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with NeoMidra.  If not, see <https://www.gnu.org/licenses/>.

"""Resolve an rclone executable for cloud saves without shipping one."""

import logging
import shutil
import sys
import zipfile
from pathlib import Path

from sff.core.utils import sff_data_dir

logger = logging.getLogger(__name__)

RCLONE_VERSION = "1.74.2"
_RCLONE_URL = (
    f"https://downloads.rclone.org/v{RCLONE_VERSION}/"
    f"rclone-v{RCLONE_VERSION}-windows-amd64.zip"
)


def _cached_exe() -> Path:
    return sff_data_dir() / "tools" / "rclone" / "rclone.exe"


def _bundled_exe() -> Path | None:
    try:
        if getattr(sys, "frozen", False):
            base = Path(getattr(sys, "_MEIPASS", ""))
        else:
            from sff.core.utils import root_folder
            base = root_folder()
        candidate = base / "third_party" / "rclone" / "rclone.exe"
        return candidate if candidate.is_file() else None
    except Exception:
        return None


def _download() -> Path | None:
    from sff.network.http_utils import download_to_path

    target = _cached_exe()
    target.parent.mkdir(parents=True, exist_ok=True)
    archive = target.parent / f"rclone-v{RCLONE_VERSION}-windows-amd64.zip"
    logger.warning("rclone not found; downloading v%s", RCLONE_VERSION)
    try:
        if not download_to_path(_RCLONE_URL, archive):
            return None
        with zipfile.ZipFile(archive) as zf:
            member = next((n for n in zf.namelist() if n.lower().endswith("rclone.exe")), None)
            if not member:
                logger.warning("rclone archive has no rclone.exe")
                return None
            payload = zf.read(member)
        tmp = target.with_suffix(".exe.tmp")
        tmp.write_bytes(payload)
        tmp.replace(target)
        return target
    except Exception as exc:
        logger.warning("rclone download failed: %s", exc)
        return None
    finally:
        try:
            if archive.exists():
                archive.unlink()
        except OSError:
            pass


def ensure_rclone_exe(*, download: bool = True) -> Path | None:
    """Return a usable rclone.exe, fetching a pinned copy on first use.

    A user-configured path takes precedence at the call sites. A system-wide
    rclone and a local development copy come before the download so offline
    installs with either of those keep working. Synchronous callers pass
    download=False so a 29 MB fetch never blocks the GUI thread.
    """
    cached = _cached_exe()
    if cached.is_file():
        return cached
    system = shutil.which("rclone")
    if system:
        return Path(system)
    bundled = _bundled_exe()
    if bundled:
        return bundled
    if not download or sys.platform != "win32":
        return None
    return _download()
