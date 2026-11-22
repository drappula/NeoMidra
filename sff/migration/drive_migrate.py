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

"""Rename the old Google Drive backup root in place."""

import logging

from sff.cloud.google_drive import find_folder

logger = logging.getLogger(__name__)

_OLD_ROOT = "SteaMidra Backups"
_NEW_ROOT = "NeoMidra Backups"


def rename_folder(service, folder_id: str, name: str) -> bool:
    """A single Drive metadata update moves the folder without duplicating storage."""
    service.files().update(fileId=folder_id, body={"name": name}).execute()
    return True


def migrate_drive(service, *, dry_run: bool = False) -> tuple[bool, str]:
    if service is None:
        return False, "not signed in to Google Drive"
    folder = find_folder(service, _OLD_ROOT, "root")
    if not folder:
        return False, "old Drive backup folder not found"
    if find_folder(service, _NEW_ROOT, "root"):
        return False, f"{_NEW_ROOT} already exists"
    if dry_run:
        return True, f"would rename {_OLD_ROOT} -> {_NEW_ROOT}"
    try:
        rename_folder(service, folder["id"], _NEW_ROOT)
    except Exception as exc:
        logger.warning("Drive backup rename failed: %s", exc)
        return False, f"rename failed: {exc}"
    logger.info("Renamed Drive backup root to %s", _NEW_ROOT)
    return True, f"renamed to {_NEW_ROOT}"
