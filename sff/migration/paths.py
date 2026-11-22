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

"""Locate a leftover SteaMidra install without assuming how NeoMidra was installed."""

import logging
import os
import sys
from pathlib import Path

from sff.core.utils import root_folder

logger = logging.getLogger(__name__)

_OLD_NAME = "SteaMidra"


def _registry_install_dir() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        import winreg

        with winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Midrags\SteaMidra"
        ) as key:
            value, _ = winreg.QueryValueEx(key, "InstallDir")
        if value:
            return Path(value)
    except OSError:
        logger.debug("No SteaMidra InstallDir registry value")
    return None


def _candidates() -> list[Path]:
    candidates: list[Path] = []
    registered = _registry_install_dir()
    if registered is not None:
        candidates.append(registered)
    if sys.platform == "win32":
        for env in ("LOCALAPPDATA", "APPDATA"):
            base = os.environ.get(env, "")
            if base:
                candidates.append(Path(base) / _OLD_NAME)
    else:
        candidates.append(Path.home() / ".local" / "share" / _OLD_NAME)
        candidates.append(Path.home() / ".config" / _OLD_NAME)
    candidates.append(root_folder(outside_internal=True).parent / _OLD_NAME)
    return candidates


def find_old_install_dir() -> Path | None:
    """Return the first existing old install directory, or None."""
    for candidate in _candidates():
        if candidate.is_dir():
            logger.info("Found old SteaMidra install at %s", candidate)
            return candidate
        logger.debug("No old install at %s", candidate)
    return None
