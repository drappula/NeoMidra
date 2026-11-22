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

"""Read-only discovery of data left behind by SteaMidra."""

import logging
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

from sff.core.storage.settings import get_setting
from sff.core.structs import Settings
from sff.core.utils import sff_data_dir
from sff.migration.paths import find_old_install_dir

logger = logging.getLogger(__name__)

_OLD_BACKUP_ROOT = "SteaMidraAllSaves"
_OLD_DRIVE_ROOT = "SteaMidra Backups"
_OLD_MARKERS = (".steamidra_exe_backups", ".steamidra_gl_cleaned", ".steamidra_write_probe")
_NEW_MARKERS = (".neomidra_exe_backups", ".neomidra_gl_cleaned", ".neomidra_write_probe")
_CREATE_NO_WINDOW = {"creationflags": 0x08000000} if sys.platform == "win32" else {}


@dataclass
class Finding:
    id: str
    kind: str
    source: str
    destination: str
    summary: str
    state: str = "ready"
    apply_kind: str = "copy"


def _remote_has_folder(rclone_exe: str, path: str) -> bool:
    try:
        proc = subprocess.run(
            [rclone_exe, "lsd", path, "--max-depth", "1", "--timeout", "15s"],
            capture_output=True, text=True, stdin=subprocess.DEVNULL,
            timeout=20, **_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        logger.warning("rclone probe failed for %s: %s", path, exc)
        return False
    return proc.returncode == 0


def discover_local(old_dir: Path, new_dir: Path) -> list[Finding]:
    from sff.migration.local_data import LOCAL_ALLOWLIST

    findings: list[Finding] = []
    for relative in LOCAL_ALLOWLIST:
        item = old_dir / relative
        if not item.exists():
            continue
        target = new_dir / relative
        findings.append(Finding(
            id=relative,
            kind="data-file" if item.is_file() else "local-backup",
            source=str(item),
            destination=str(target),
            summary=f"{relative} -> {new_dir.name}",
            state="conflict" if target.exists() else "ready",
            apply_kind="copy",
        ))
    backup_root = old_dir / _OLD_BACKUP_ROOT
    if backup_root.is_dir():
        findings.append(Finding(
            id=_OLD_BACKUP_ROOT,
            kind="local-backup",
            source=str(backup_root),
            destination=str(new_dir / "NeoMidraAllSaves"),
            summary="Cloud-save backups under the old name",
            state="conflict" if (new_dir / "NeoMidraAllSaves").exists() else "ready",
            apply_kind="copy",
        ))
    return findings


def discover_rclone(remote_dest: str, rclone_exe: str) -> list[Finding]:
    if not remote_dest or not rclone_exe:
        return []
    parent = remote_dest.rstrip("/")
    source = f"{parent}/{_OLD_BACKUP_ROOT}"
    if not _remote_has_folder(rclone_exe, source):
        logger.debug("No old rclone backup folder at %s", source)
        return []
    return [Finding(
        id="rclone-backup",
        kind="rclone-backup",
        source=source,
        destination=f"{parent}/NeoMidraAllSaves",
        summary=f"Cloud-save backups on {parent.split(':')[0]}",
        apply_kind="move",
    )]


def discover_drive(service) -> list[Finding]:
    if service is None:
        return [Finding(
            id="drive-backup",
            kind="drive-backup",
            source="",
            destination="NeoMidra Backups",
            summary="Google Drive backups need Google Drive sign-in first",
            state="needs-credentials",
            apply_kind="rename",
        )]
    try:
        from sff.cloud.google_drive import find_folder

        folder = find_folder(service, _OLD_DRIVE_ROOT, "root")
    except Exception as exc:
        logger.warning("Could not look up old Drive backup folder: %s", exc)
        folder = None
    if not folder:
        logger.debug("No old Drive backup folder found")
        return []
    return [Finding(
        id="drive-backup",
        kind="drive-backup",
        source=_OLD_DRIVE_ROOT,
        destination="NeoMidra Backups",
        summary="Google Drive backups under the old name",
        state="conflict" if folder.get("name") == "NeoMidra Backups" else "ready",
        apply_kind="rename",
    )]


def discover_markers(steam_paths: list[Path]) -> list[Finding]:
    findings: list[Finding] = []
    for steam_root in steam_paths:
        common = steam_root / "steamapps" / "common"
        if not common.is_dir():
            common = steam_root / "common"
        search_dirs = [steam_root]
        if common.is_dir():
            search_dirs.extend(p for p in common.iterdir() if p.is_dir())
        for folder in search_dirs:
            for old, new in zip(_OLD_MARKERS, _NEW_MARKERS):
                marker = folder / old
                if marker.exists():
                    findings.append(Finding(
                        id=f"{folder.name}:{old}",
                        kind="game-marker",
                        source=str(marker),
                        destination=str(folder / new),
                        summary=f"{old} in {folder.name}",
                        state="conflict" if (folder / new).exists() else "ready",
                        apply_kind="rename",
                    ))
    return findings


def _steam_paths() -> list[Path]:
    raw = get_setting(Settings.STEAM_PATH)
    if not raw:
        return []
    root = Path(raw)
    return [root] if root.is_dir() else []


def _drive_service():
    try:
        from sff.cloud.google_drive import get_service

        return get_service()
    except Exception as exc:
        logger.warning("Could not create Google Drive service: %s", exc)
        return None


def discover_all() -> list[Finding]:
    """Compose all discoverers; a failure in one must not hide the others."""
    findings: list[Finding] = []
    old = find_old_install_dir()
    if old:
        try:
            findings.extend(discover_local(old, sff_data_dir()))
        except Exception as exc:
            logger.warning("Local migration discovery failed: %s", exc)
    try:
        from sff.cloud.rclone_binary import ensure_rclone_exe

        exe = ensure_rclone_exe()
        remote = get_setting(Settings.CLOUD_RCLONE_REMOTE) or ""
        if exe and remote:
            findings.extend(discover_rclone(remote, str(exe)))
    except Exception as exc:
        logger.warning("rclone migration discovery failed: %s", exc)
    try:
        findings.extend(discover_drive(_drive_service()))
    except Exception as exc:
        logger.warning("Drive migration discovery failed: %s", exc)
    try:
        findings.extend(discover_markers(_steam_paths()))
    except Exception as exc:
        logger.warning("Marker migration discovery failed: %s", exc)
    return findings
