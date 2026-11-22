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

"""One-time flags controlling the migration offer."""

import logging

from sff.core.storage.settings import get_setting, set_setting
from sff.core.structs import Settings

logger = logging.getLogger(__name__)


def is_dismissed() -> bool:
    return bool(get_setting(Settings.MIGRATION_DISMISSED))


def set_dismissed() -> None:
    logger.debug("Migration offer dismissed for this version")
    set_setting(Settings.MIGRATION_DISMISSED, True)


def is_completed() -> bool:
    return bool(get_setting(Settings.MIGRATION_COMPLETED))


def mark_completed() -> None:
    logger.debug("Migration marked complete")
    set_setting(Settings.MIGRATION_COMPLETED, True)
