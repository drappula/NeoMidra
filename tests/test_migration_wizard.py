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

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from sff.core.storage import settings as settings_module
from sff.migration import paths, state


class MigrationWizardTests(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        self._settings_patch = patch.object(
            settings_module, "SETTINGS_FILE", self.root / "settings.bin"
        )
        self._settings_patch.start()
        settings_module._invalidate_cache()

    def tearDown(self):
        self._settings_patch.stop()
        settings_module._invalidate_cache()
        self._tmp.cleanup()

    def test_no_old_install_returns_no_findings(self):
        with patch("sff.migration.paths._candidates", return_value=[]):
            self.assertIsNone(paths.find_old_install_dir())

    def test_old_install_dir_is_found_from_candidate_list(self):
        old = self.root / "SteaMidra"
        old.mkdir()
        with patch("sff.migration.paths._candidates", return_value=[old]):
            self.assertEqual(paths.find_old_install_dir(), old)

    def test_dismiss_and_complete_state_round_trip(self):
        state.set_dismissed()
        self.assertTrue(state.is_dismissed())
        state.mark_completed()
        self.assertTrue(state.is_completed())


if __name__ == "__main__":
    unittest.main()
