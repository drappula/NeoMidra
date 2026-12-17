# SteaMidra - Steam game setup and manifest tool (SFF)
# Copyright (c) 2025-2026 Midrag (https://github.com/Midrags)
#
# This file is part of SteaMidra.
#
# SteaMidra is free software: you can redistribute it and/or modify
# it under the terms of the GNU General Public License as published by
# the Free Software Foundation, either version 3 of the License, or
# (at your option) any later version.
#
# SteaMidra is distributed in the hope that it will be useful,
# but WITHOUT ANY WARRANTY; without even the implied warranty of
# MERCHANTABILITY or FITNESS FOR A PARTICULAR PURPOSE. See the
# GNU General Public License for more details.
#
# You should have received a copy of the GNU General Public License
# along with SteaMidra. If not, see <https://www.gnu.org/licenses/>.

import concurrent.futures
import io
import logging
import struct
import sys
import tempfile
import time
import tomllib
import unittest
import zipfile
import http.server
import threading
import subprocess
import socket
from pathlib import Path
from unittest.mock import patch

from sff.manifest.identity import inspect_manifest, validate_manifest, decode_exact, publish_manifest
from sff.network import provider_quota
from sff.network.provider_credentials import export_credentials, _merge_manifest_config
from sff.network.manifest_transport import bounded_get


def varint(value):
    result = bytearray()
    while value > 127:
        result.append((value & 127) | 128)
        value >>= 7
    result.append(value)
    return bytes(result)


def manifest(depot=654321, gid=2**64 - 2, pad=0):
    payload = b"\x12" + varint(pad) + b"p" * pad if pad else b""
    metadata = b"\x08" + varint(depot) + b"\x10" + varint(gid)
    return (struct.pack("<II", 0x71F617D0, len(payload)) + payload
            + struct.pack("<II", 0x1F4812BE, len(metadata)) + metadata
            + struct.pack("<III", 0x1B81B817, 0, 0x32C415AB))


def reserve_worker(args):
    root, account = args
    return provider_quota.reserve(root, account)[0]


class ManifestContracts(unittest.TestCase):
    def setUp(self):
        base = Path.home() / "AppData/Local/Temp/opencode" if sys.platform == "win32" else None
        self.directory = tempfile.TemporaryDirectory(prefix="sff-manifest-contract-", dir=base)
        self.root = Path(self.directory.name)

    def tearDown(self):
        self.directory.cleanup()

    def test_identity_and_malformed_wire(self):
        raw = manifest()
        self.assertEqual(inspect_manifest(raw), (654321, 2**64 - 2))
        for n in range(len(raw)):
            with self.assertRaises(ValueError):
                inspect_manifest(raw[:n])
        for depot, gid in ((654320, 2**64 - 2), (654321, 1)):
            with self.assertRaises(ValueError):
                validate_manifest(raw, depot, gid)
        with self.assertRaises(ValueError):
            inspect_manifest(raw + b"x")
        metadata = b"\x08\x81\x00\x10\x01"
        malformed = struct.pack("<IIII", 0x71F617D0, 0, 0x1F4812BE, len(metadata)) + metadata + struct.pack("<III", 0x1B81B817, 0, 0x32C415AB)
        with self.assertRaises(ValueError):
            inspect_manifest(malformed)
        self.assertEqual(inspect_manifest(manifest(pad=9 * 1024 * 1024)), (654321, 2**64 - 2))

    def test_zip_exact_identity_traversal_duplicates_and_crc(self):
        name = f"654321_{2**64 - 2}.manifest"
        for names, valid in (([name], True), (["../" + name], False), ([name, "dir/" + name], False)):
            buf = io.BytesIO()
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as archive:
                for entry in names:
                    archive.writestr(entry, manifest())
            if valid:
                self.assertEqual(decode_exact(buf.getvalue(), 654321, 2**64 - 2), manifest())
            else:
                with self.assertRaises(ValueError):
                    decode_exact(buf.getvalue(), 654321, 2**64 - 2)
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as archive:
            archive.writestr(name, manifest())
        corrupt = bytearray(buf.getvalue())
        corrupt[30 + len(name) + 3] ^= 1
        with self.assertRaises(zipfile.BadZipFile):
            decode_exact(corrupt, 654321, 2**64 - 2)

    def test_unicode_atomic_publication_and_corrupt_recovery(self):
        directory = self.root / "缓存"
        target = publish_manifest(directory, manifest(), 654321, 2**64 - 2)
        target.write_bytes(b"bad")
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            futures = [pool.submit(publish_manifest, directory, manifest(), 654321, 2**64 - 2) for _ in range(8)]
            for future in futures:
                self.assertEqual(future.result(), target)
        self.assertEqual(target.read_bytes(), manifest())
        self.assertFalse(list(directory.glob("*.tmp")))

    @unittest.skipUnless(sys.platform == "win32", "DPAPI requires Windows")
    def test_dpapi_version_keys_and_private_acl(self):
        import win32crypt
        import win32security
        values = {"hubcap_api_key": "test-only-key", "ryuu_premium_key": "", "depotbox_api_key": ""}
        self.assertTrue(export_credentials(self.root, values))
        path = self.root / "lumacore/provider_credentials.dat"
        encrypted = path.read_bytes()
        self.assertNotIn(b"test-only-key", encrypted)
        plaintext = win32crypt.CryptUnprotectData(encrypted, None, None, None, 1)[1]
        parsed = tomllib.loads(plaintext.decode())
        self.assertEqual(parsed, dict(values, schema_version=1))
        descriptor = win32security.GetFileSecurity(str(path), win32security.DACL_SECURITY_INFORMATION)
        self.assertEqual(descriptor.GetSecurityDescriptorDacl().GetAceCount(), 2)
        control, _ = descriptor.GetSecurityDescriptorControl()
        self.assertTrue(control & win32security.SE_DACL_PROTECTED)
        with self.assertRaises(ValueError):
            export_credentials(self.root, {"hubcap_api_key": "bad\r\nheader"})

    def test_config_merge_keeps_unrelated_settings_and_order(self):
        text = '# existing\n[dev]\ncef_debug_port = 9123\n[manifest_update]\nenabled = false\nmax_manifest_bytes = 12345\n[log]\nverbose = true\n'
        merged = _merge_manifest_config(text, tomllib.loads(text), {"enabled": True, "sources": ["ryuu", "luatools"]})
        parsed = tomllib.loads(merged.decode())
        self.assertEqual(parsed["dev"]["cef_debug_port"], 9123)
        self.assertEqual(parsed["manifest_update"]["sources"], ["ryuu", "luatools"])
        self.assertEqual(parsed["manifest_update"]["max_manifest_bytes"], 12345)
        self.assertTrue(parsed["log"]["verbose"])

    def test_free_sources_are_the_only_credential_free_choice(self):
        from sff.network.provider_credentials import (CAPABILITIES, free_source_names, save_runtime_settings,
                                                      source_label)
        free = CAPABILITIES["free"]
        self.assertEqual(source_label("free"), "Free Sources")
        self.assertTrue(free["manifest_bytes"])
        self.assertFalse(free["credential"])
        # Chain order LumaCore walks: LuaTools first, then the code mirrors.
        self.assertEqual(free_source_names(), ["luatools", "manifestdex", "steamrun", "wudrm"])
        for name in free_source_names():
            self.assertTrue(CAPABILITIES[name]["hidden"], name)
            self.assertFalse(CAPABILITIES[name]["credential"], name)
        selectable = [name for name, caps in CAPABILITIES.items() if not caps.get("hidden")]
        self.assertEqual(selectable, ["free", "hubcap", "ryuu", "depotbox"])
        merged = _merge_manifest_config("[manifest_update]\nenabled = true\n",
                                        {"manifest_update": {"enabled": True}},
                                        {"sources": ["free", "hubcap", "ryuu"]})
        self.assertEqual(tomllib.loads(merged.decode())["manifest_update"]["sources"], ["free", "hubcap", "ryuu"])
        with patch("sff.network.provider_credentials.export_credentials", return_value=True), \
             patch("sff.network.provider_credentials.sync_runtime_configuration", return_value=True), \
             patch("sff.core.storage.settings.set_setting"):
            with self.assertRaisesRegex(ValueError, "Free Sources already includes"):
                save_runtime_settings(self.root, True, ["free", "luatools"])
            with self.assertRaisesRegex(ValueError, "at most once"):
                save_runtime_settings(self.root, True, ["free", "free"])

    def test_two_process_reservations_and_uncertain_charge(self):
        account = provider_quota.account_id("hubcap", "test-only-key")
        provider_quota.observe(self.root, account, 3)
        with concurrent.futures.ProcessPoolExecutor(2) as pool:
            results = list(pool.map(reserve_worker, [(str(self.root), account)] * 12))
        self.assertEqual(sum(results), 3)
        self.assertFalse(provider_quota.reserve(self.root, account)[0])
        provider_quota.refund_unsent(self.root, account, 1)
        self.assertTrue(provider_quota.reserve(self.root, account)[0])

    def test_probe_preserves_pending_reservation(self):
        account = provider_quota.account_id("hubcap", "pending-key")
        provider_quota.observe(self.root, account, 1)
        allowed, _, reservation = provider_quota.reserve(self.root, account)
        self.assertTrue(allowed)
        before = provider_quota.sequence(self.root, account)
        provider_quota.observe(self.root, account, 1, before_probe=before)
        self.assertFalse(provider_quota.reserve(self.root, account)[0])
        provider_quota.complete(self.root, account, reservation)
        before = provider_quota.sequence(self.root, account)
        provider_quota.observe(self.root, account, 1, before_probe=before)
        self.assertTrue(provider_quota.reserve(self.root, account)[0])
        before = provider_quota.sequence(self.root, account)
        provider_quota.observe(self.root, account, 10, int(time.time()) - 1, before)
        self.assertTrue(provider_quota.reserve(self.root, account)[0])

    def test_out_of_order_usage_cannot_restore_budget(self):
        account = provider_quota.account_id("hubcap", "stale-probe-key")
        provider_quota.observe(self.root, account, 1)
        older = provider_quota.sequence(self.root, account)
        allowed, _, reservation = provider_quota.reserve(self.root, account)
        self.assertTrue(allowed)
        provider_quota.complete(self.root, account, reservation)
        newer = provider_quota.sequence(self.root, account)
        provider_quota.observe(self.root, account, 0, before_probe=newer)
        self.assertFalse(provider_quota.observe(self.root, account, 1, before_probe=older))
        self.assertFalse(provider_quota.reserve(self.root, account)[0])

    def test_secret_setting_log_redaction(self):
        from sff.core.storage import settings
        from sff.core.structs import Settings
        with patch.object(settings, "SETTINGS_FILE", self.root / "settings.bin"), patch.object(settings, "_SETTINGS_CACHE", {}), \
             patch("sff.network.provider_credentials.setting_changed"), patch.object(settings, "keyring_encrypt", lambda value: b"encrypted"):
            with self.assertLogs(settings.logger, logging.DEBUG) as captured:
                settings.set_setting(Settings.HUBCAP_KEY, "private-test-secret")
            self.assertNotIn("private-test-secret", "\n".join(captured.output))
            self.assertIn("<redacted>", "\n".join(captured.output))

    def test_trickled_headers_obey_total_deadline(self):
        class Handler(http.server.BaseHTTPRequestHandler):
            def log_message(self, *_):
                pass

            def do_GET(self):
                try:
                    for byte in b"HTTP/1.0 200 OK\r\nContent-Length: 0\r\n\r\n":
                        self.wfile.write(bytes([byte]))
                        self.wfile.flush()
                        time.sleep(0.02)
                except OSError:
                    pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        worker = threading.Thread(target=server.serve_forever)
        worker.start()
        try:
            start = time.monotonic()
            with self.assertRaises(TimeoutError):
                bounded_get(f"http://127.0.0.1:{server.server_port}", timeout=0.4)
            self.assertLess(time.monotonic() - start, 0.8)
        finally:
            server.shutdown()
            server.server_close()
            worker.join()

    def test_stalled_dns_does_not_extend_caller_deadline(self):
        entered = threading.Event()
        release = threading.Event()
        original = socket.getaddrinfo

        def slow_dns(*args, **kwargs):
            entered.set()
            release.wait(2)
            return original("127.0.0.1", 9, type=socket.SOCK_STREAM)

        try:
            with patch("socket.getaddrinfo", slow_dns):
                start = time.monotonic()
                with self.assertRaises(TimeoutError):
                    bounded_get("http://manifest-contract.invalid/", timeout=0.3)
                self.assertLess(time.monotonic() - start, 0.7)
                self.assertTrue(entered.is_set())
        finally:
            release.set()

    def test_cpp_credential_and_quota_interop(self):
        executable = Path(__file__).resolve().parents[2] / "LumaCore/build/Debug/ManifestContracts.exe"
        if sys.platform != "win32" or not executable.is_file():
            self.skipTest("Native contract executable not built")
        export_credentials(self.root, {"hubcap_api_key": "interop-test-key"})
        output = subprocess.run([str(executable), "--credentials", str(self.root / "lumacore/provider_credentials.dat")],
                                capture_output=True, text=True, timeout=10)
        self.assertEqual(output.returncode, 0, output.stderr)
        account = provider_quota.account_id("hubcap", "interop-test-key")
        provider_quota.observe(self.root, account, 3)
        child = subprocess.Popen([str(executable), "--reserve", str(self.root), account], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        accepted = sum(provider_quota.reserve(self.root, account)[0] for _ in range(6))
        stdout, stderr = child.communicate(timeout=15)
        self.assertEqual(child.returncode, 0, stderr)
        self.assertEqual(accepted + int(stdout.strip()), 3)

    def test_update_selection_preserves_explicit_version(self):
        from sff.lua import update_pins
        from sff.game.update_prompt_override import get_excluded_depots
        root = self.root / "config/stplug-in"
        root.mkdir(parents=True)
        lua = root / "654320.lua"
        lua.write_text('addappid(654320)\naddappid(654321)\nsetManifestid(654321,"18446744073709551614")\n', encoding="utf-8")
        with patch.object(update_pins, "_LOCAL_NAME_CACHE", {}):
            result = update_pins.apply_selection(self.root, ["654320"])
            self.assertTrue(result["ok"])
            self.assertIn('-- setManifestid(654321,"18446744073709551614")', lua.read_text())
            self.assertEqual(get_excluded_depots(self.root), {"654321"})
            result = update_pins.apply_selection(self.root, [])
            self.assertTrue(result["ok"])
            self.assertIn('\nsetManifestid(654321,"18446744073709551614")', lua.read_text())
            self.assertEqual(get_excluded_depots(self.root), set())


class OnlineFixPresenceConfig(unittest.TestCase):
    """The online-fix presence toggle writes one key and nothing else."""

    def test_only_the_presence_key_changes(self):
        from sff.network.provider_credentials import _set_table_key

        src = ('[log]\nverbose = true\n\n[onlinefix]\n# note\ninject_enabled = true\n'
               'exclude_apps = [1, 2]\n\n[boot]\ndiagnostic_popup = false\n')
        out = _set_table_key(src, "onlinefix", "show_presence", False)
        self.assertIn("# note", out)
        parsed = tomllib.loads(out)
        self.assertFalse(parsed["onlinefix"]["show_presence"])
        self.assertTrue(parsed["onlinefix"]["inject_enabled"])
        self.assertEqual(parsed["onlinefix"]["exclude_apps"], [1, 2])
        self.assertFalse(parsed["boot"]["diagnostic_popup"])

        # Second write replaces in place instead of appending a duplicate key.
        again = _set_table_key(out, "onlinefix", "show_presence", True)
        self.assertEqual(again.count("show_presence"), 1)
        self.assertTrue(tomllib.loads(again)["onlinefix"]["show_presence"])

        # Missing table: created, rest of the file untouched.
        created = _set_table_key("[log]\n", "onlinefix", "show_presence", True)
        self.assertTrue(tomllib.loads(created)["onlinefix"]["show_presence"])
        self.assertIn("[log]", created)


if __name__ == "__main__":
    unittest.main()
