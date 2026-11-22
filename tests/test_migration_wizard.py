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
from unittest.mock import MagicMock, patch

from sff.core.storage import settings as settings_module
from sff.migration import (
    discover,
    drive_migrate,
    engine,
    local_data,
    paths,
    rclone_migrate,
    state,
)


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

    def test_discover_local_marks_existing_destination_as_conflict(self):
        old = self.root / "SteaMidra"
        new = self.root / "NeoMidra"
        old.mkdir()
        new.mkdir()
        (old / "gdrive_token.json").write_text("{}")
        (new / "gdrive_token.json").write_text("{}")
        found = discover.discover_local(old, new)
        item = next(f for f in found if f.id == "gdrive_token.json")
        self.assertEqual(item.state, "conflict")

    def test_discover_local_includes_allowlisted_directories(self):
        old = self.root / "SteaMidra"
        new = self.root / "NeoMidra"
        (old / "saved_lua").mkdir(parents=True)
        (old / "saved_lua" / "123.lua").write_text("addappid(123)")
        found = discover.discover_local(old, new)
        item = next(f for f in found if f.id == "saved_lua")
        self.assertEqual(item.kind, "local-backup")
        self.assertEqual(item.state, "ready")

    def test_settings_pair_is_one_finding_even_when_new_settings_exists(self):
        old = self.root / "SteaMidra"
        new = self.root / "NeoMidra"
        old.mkdir()
        new.mkdir()
        (old / "settings.bin").write_bytes(b"old")
        (old / ".sff_encryption_key").write_bytes(b"key")
        (new / "settings.bin").write_bytes(b"new")
        found = discover.discover_local(old, new)
        pair = [f for f in found if f.id == discover.SETTINGS_PAIR_ID]
        self.assertEqual(len(pair), 1)
        self.assertEqual(pair[0].state, "ready")
        self.assertFalse([f for f in found if f.id == "settings.bin"])

    def test_settings_pair_applies_both_files_together(self):
        old = self.root / "SteaMidra"
        new = self.root / "NeoMidra"
        old.mkdir()
        new.mkdir()
        (old / "settings.bin").write_bytes(b"old")
        (old / ".sff_encryption_key").write_bytes(b"key")
        (new / "settings.bin").write_bytes(b"new")
        pair = next(
            f for f in discover.discover_local(old, new)
            if f.id == discover.SETTINGS_PAIR_ID
        )
        result = engine.apply(pair)
        self.assertTrue(result.ok)
        self.assertEqual((new / "settings.bin").read_bytes(), b"old")
        self.assertEqual((new / ".sff_encryption_key").read_bytes(), b"key")

    def test_discover_rclone_reads_parent_setting_and_appends_leaf(self):
        with patch(
            "sff.migration.discover._remote_has_folder", side_effect=[True, False]
        ):
            found = discover.discover_rclone("mega:SteaMidra/Saves", "rclone.exe")
        self.assertEqual(found[0].source, "mega:SteaMidra/Saves/SteaMidraAllSaves")
        self.assertEqual(found[0].destination, "mega:SteaMidra/Saves/NeoMidraAllSaves")
        self.assertEqual(found[0].state, "ready")

    def test_discover_rclone_marks_existing_destination_as_conflict(self):
        with patch("sff.migration.discover._remote_has_folder", return_value=True):
            found = discover.discover_rclone("mega:SteaMidra/Saves", "rclone.exe")
        self.assertEqual(found[0].state, "conflict")

    def test_discover_drive_without_service_is_needs_credentials(self):
        found = discover.discover_drive(None)
        self.assertEqual(found[0].state, "needs-credentials")

    def test_copy_local_item_creates_parent_and_copies(self):
        src = self.root / "old" / "gdrive_token.json"
        src.parent.mkdir()
        src.write_text("{}")
        ok, _ = local_data.copy_local_item(
            src, self.root / "new" / "gdrive_token.json", replace=False
        )
        self.assertTrue(ok)
        self.assertEqual((self.root / "new" / "gdrive_token.json").read_text(), "{}")

    def test_copy_local_item_skips_existing_without_replace(self):
        src = self.root / "old" / "settings.bin"
        src.parent.mkdir(parents=True)
        src.write_bytes(b"old")
        dst = self.root / "new" / "settings.bin"
        dst.parent.mkdir(parents=True)
        dst.write_bytes(b"new")
        ok, msg = local_data.copy_local_item(src, dst, replace=False)
        self.assertFalse(ok)
        self.assertIn("exists", msg)
        self.assertEqual(dst.read_bytes(), b"new")

    def test_falls_back_to_copy_when_move_unsupported(self):
        with patch("sff.migration.rclone_migrate.rclone_supports_move", return_value=False), \
             patch("sff.migration.rclone_migrate._run") as run, \
             patch("sff.migration.rclone_migrate._folder_stats", return_value=(3, 100)):
            run.return_value.returncode = 0
            ok, _ = rclone_migrate.migrate_rclone(
                "rclone.exe", "mega:a/SteaMidraAllSaves",
                "mega:a/NeoMidraAllSaves", delete_originals=False,
            )
        self.assertTrue(ok)
        argv = run.call_args.args[0]
        self.assertEqual(argv[1], "copy")
        self.assertNotIn("deletefile", argv)

    def test_requires_dirmove_for_server_side_move(self):
        with patch("sff.migration.rclone_migrate._run") as run:
            run.return_value.returncode = 0
            run.return_value.stdout = '{"Features": {"Move": true, "DirMove": false}}'
            self.assertFalse(rclone_migrate.rclone_supports_move("rclone.exe", "mega:"))
            run.return_value.stdout = '{"Features": {"Move": true, "DirMove": true}}'
            self.assertTrue(rclone_migrate.rclone_supports_move("rclone.exe", "mega:"))

    def test_verification_failure_never_purges_originals(self):
        with patch("sff.migration.rclone_migrate.rclone_supports_move", return_value=False), \
             patch("sff.migration.rclone_migrate._run") as run, \
             patch("sff.migration.rclone_migrate._folder_stats",
                   side_effect=[(3, 100), (-1, -1)]):
            run.return_value.returncode = 0
            ok, _ = rclone_migrate.migrate_rclone(
                "rclone.exe", "mega:a/SteaMidraAllSaves",
                "mega:a/NeoMidraAllSaves", delete_originals=True,
            )
        self.assertFalse(ok)
        self.assertFalse(
            any(call.args[0][1] == "purge" for call in run.call_args_list)
        )

    def test_uses_moveto_when_move_is_supported(self):
        with patch("sff.migration.rclone_migrate.rclone_supports_move", return_value=True), \
             patch("sff.migration.rclone_migrate._run") as run:
            run.return_value.returncode = 0
            rclone_migrate.migrate_rclone(
                "rclone.exe", "mega:a/SteaMidraAllSaves",
                "mega:a/NeoMidraAllSaves", delete_originals=False,
            )
        self.assertEqual(run.call_args.args[0][1], "moveto")

    def test_drive_rename_is_a_single_metadata_call(self):
        service = MagicMock()

        def find(_service, name, _parent):
            return {"id": "abc"} if name == "SteaMidra Backups" else None

        with patch("sff.migration.drive_migrate.find_folder", side_effect=find), \
             patch("sff.migration.drive_migrate.rename_folder") as rename:
            ok, _ = drive_migrate.migrate_drive(service)
        self.assertTrue(ok)
        rename.assert_called_once_with(service, "abc", "NeoMidra Backups")

    def test_apply_isolates_failures_and_writes_report(self):
        good = discover.Finding("a", "data-file", "a", "b", "A", "ready", "copy")
        bad = discover.Finding("b", "rclone-backup", "c", "d", "B", "ready", "move")

        def fake_apply(f, *, delete_originals=False):
            if f.id == "b":
                raise RuntimeError("remote down")
            return engine.Result(f.id, True, "ok")

        with patch("sff.migration.engine.apply", side_effect=fake_apply):
            results = engine.run([good, bad], log=lambda *_: None)
        self.assertEqual([r.ok for r in results], [True, False])
        report = self.root / "migration_report.txt"
        engine.write_report(results, report)
        text = report.read_text()
        self.assertIn("remote down", text)
        self.assertIn("[OK]", text)

    def test_drive_credentials_failure_is_isolated(self):
        drive_finding = discover.Finding(
            "drive", "drive-backup", "", "", "", "needs-credentials", "rename"
        )
        results = engine.run([drive_finding], log=lambda *_: None)
        self.assertFalse(results[0].ok)
        self.assertIn("sign in", results[0].message.lower())

    def test_selected_ids_only_ready(self):
        from sff.gui.dialogs.migration_dialog import selected_ids

        findings = [
            discover.Finding("a", "data-file", "a", "b", "", "ready", "copy"),
            discover.Finding("b", "data-file", "c", "d", "", "conflict", "copy"),
        ]
        self.assertEqual(selected_ids(findings, {"a", "b"}), ["a"])

    def test_should_mark_completed_only_on_success(self):
        from sff.gui.dialogs.migration_dialog import should_mark_completed

        self.assertFalse(should_mark_completed([engine.Result("a", False, "failed")]))
        self.assertTrue(
            should_mark_completed(
                [engine.Result("a", False, "failed"), engine.Result("b", True, "ok")]
            )
        )

    def test_startup_hook_does_nothing_when_completed(self):
        from types import SimpleNamespace

        from sff.gui.dialogs import migration_dialog

        window = SimpleNamespace()
        with patch("sff.migration.state.is_completed", return_value=True), \
             patch.object(migration_dialog, "MigrationDialog") as dialog:
            migration_dialog.offer_if_needed(window)
        dialog.assert_not_called()

    def test_bridge_exposes_open_migration_wizard(self):
        from sff.gui.web_bridge import WebBridge

        self.assertTrue(callable(getattr(WebBridge, "open_migration_wizard", None)))

    def test_allowlist_excludes_binaries(self):
        for forbidden in ("SteaMidra_GUI.exe", "Uninstall.exe", "SteaMidra.ico"):
            self.assertNotIn(forbidden, local_data.LOCAL_ALLOWLIST)
        self.assertIn("_internal/sff/lua/fallback_depotkeys.json", local_data.LOCAL_ALLOWLIST)


if __name__ == "__main__":
    unittest.main()
