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

"""Rename old marker folders written into Steam and game directories."""

import logging
from pathlib import Path

logger = logging.getLogger(__name__)

MARKER_RENAMES = {
    ".steamidra_exe_backups": ".neomidra_exe_backups",
    ".steamidra_gl_cleaned": ".neomidra_gl_cleaned",
    ".steamidra_write_probe": ".neomidra_write_probe",
}


def rename_marker(path: Path) -> tuple[bool, str]:
    """Rename one marker. A missing source means it was already handled."""
    new_name = MARKER_RENAMES.get(path.name)
    if not new_name:
        return False, f"unknown marker: {path.name}"
    if not path.exists():
        return False, f"{path.name} is missing"
    destination = path.parent / new_name
    if destination.exists():
        return False, f"{new_name} already exists"
    try:
        path.rename(destination)
    except OSError as exc:
        logger.warning("Could not rename marker %s: %s", path, exc)
        return False, f"rename failed: {exc}"
    logger.info("Renamed marker %s -> %s", path, destination)
    return True, f"renamed to {new_name}"
