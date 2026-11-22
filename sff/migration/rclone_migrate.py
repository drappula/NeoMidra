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

"""Migrate cloud-save backups between rclone remote folders."""

import logging
import subprocess
import sys

logger = logging.getLogger(__name__)
_CREATE_NO_WINDOW = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


def _run(argv: list[str], *, timeout: int = 600) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        argv, capture_output=True, text=True, stdin=subprocess.DEVNULL,
        timeout=timeout, **_CREATE_NO_WINDOW,
    )


def rclone_supports_move(rclone_exe: str, remote: str) -> bool:
    """True only when the backend can server-side move files and directories."""
    root = remote.split(":")[0] + ":" if ":" in remote else remote + ":"
    try:
        proc = _run([rclone_exe, "backend", "features", root], timeout=20)
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("Could not probe rclone move support for %s: %s", root, exc)
        return False
    if proc.returncode != 0:
        logger.warning("rclone feature probe failed for %s: %s", root, proc.stderr[:200])
        return False
    text = proc.stdout.lower()
    file_move = '"move": true' in text or "move: true" in text
    dir_move = '"dirmove": true' in text or "dirmove: true" in text
    supported = file_move and dir_move
    logger.debug("Server-side directory move for %s: %s", root, supported)
    return supported


def _folder_stats(rclone_exe: str, path: str) -> tuple[int, int]:
    proc = _run([rclone_exe, "lsjson", "-R", "--files-only", path])
    if proc.returncode != 0:
        return -1, -1
    import json

    try:
        items = json.loads(proc.stdout)
    except ValueError:
        return -1, -1
    return len(items), sum(int(item.get("Size", 0)) for item in items)


def migrate_rclone(
    rclone_exe: str, source: str, destination: str, *, delete_originals: bool
) -> tuple[bool, str]:
    """Move the backup folder, or copy + verify when move is unavailable."""
    if rclone_supports_move(rclone_exe, source):
        proc = _run([rclone_exe, "moveto", source, destination])
        if proc.returncode != 0:
            return False, f"rclone moveto failed: {proc.stderr[:200]}"
        return True, f"moved to {destination}"

    before_count, before_size = _folder_stats(rclone_exe, source)
    proc = _run([rclone_exe, "copy", source, destination, "--update", "--verify"])
    if proc.returncode != 0:
        return False, f"rclone copy failed: {proc.stderr[:200]}"
    after_count, after_size = _folder_stats(rclone_exe, destination)
    verified = (
        before_count >= 0 and after_count >= 0
        and after_count == before_count and after_size == before_size
    )
    if not verified:
        return False, (
            f"verification failed: {before_count}/{before_size} vs "
            f"{after_count}/{after_size}"
        )
    if delete_originals:
        purge = _run([rclone_exe, "purge", source])
        if purge.returncode != 0:
            logger.warning("Could not remove original %s: %s", source, purge.stderr[:200])
    return True, f"copied to {destination}"
