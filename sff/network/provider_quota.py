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

import contextlib
import ctypes
import hashlib
import json
import os
import sys
import time
import tomllib
from pathlib import Path
from sff.network.provider_credentials import atomic_write


def account_id(provider, key):
    return hashlib.sha256((provider + "\0" + key).encode("utf-8")).hexdigest()


@contextlib.contextmanager
def usage_lock(root, timeout=2.0):
    directory = Path(root) / "lumacore/state"
    directory.mkdir(parents=True, exist_ok=True)
    lock = directory / "provider_usage.lock"
    with lock.open("a+b") as stream:
        deadline = time.monotonic() + timeout
        if sys.platform == "win32":
            import msvcrt
            from ctypes import wintypes

            class Overlapped(ctypes.Structure):
                _fields_ = [("Internal", ctypes.c_size_t), ("InternalHigh", ctypes.c_size_t),
                            ("Offset", wintypes.DWORD), ("OffsetHigh", wintypes.DWORD), ("hEvent", wintypes.HANDLE)]

            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.LockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(Overlapped)]
            kernel.UnlockFileEx.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(Overlapped)]
            handle = msvcrt.get_osfhandle(stream.fileno())
            offset = Overlapped()
            while not kernel.LockFileEx(handle, 3, 0, 1, 0, ctypes.byref(offset)):
                error = ctypes.get_last_error()
                if error != 33 or time.monotonic() >= deadline:
                    raise TimeoutError("Provider usage lock unavailable")
                time.sleep(0.005)
            try:
                yield directory / "provider_usage.toml"
            finally:
                kernel.UnlockFileEx(handle, 0, 1, 0, ctypes.byref(offset))
        else:
            import fcntl
            while True:
                try:
                    fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise TimeoutError("Provider usage lock unavailable") from None
                    time.sleep(0.005)
            try:
                yield directory / "provider_usage.toml"
            finally:
                fcntl.flock(stream, fcntl.LOCK_UN)


def _read(path):
    if not path.exists():
        return {"schema_version": 1, "accounts": {}}
    if path.stat().st_size > 1048576:
        raise ValueError("Provider usage state exceeds limit")
    data = tomllib.loads(path.read_text(encoding="utf-8"))
    if data.get("schema_version") != 1 or len(data.get("accounts", {})) > 64:
        raise ValueError("Invalid provider usage schema")
    return data


def _write(path, data):
    lines = ["schema_version = 1"]
    def table(prefix, values):
        lines.append("[" + ".".join(json.dumps(part) for part in prefix) + "]")
        for name, value in values.items():
            if isinstance(value, dict):
                continue
            if not isinstance(value, int):
                raise ValueError("Invalid provider usage value")
            lines.append(f"{json.dumps(name)} = {value}")
        for name, value in values.items():
            if isinstance(value, dict):
                table(prefix + [name], value)
    for account, buckets in data.get("accounts", {}).items():
        for bucket, values in buckets.items():
            table(["accounts", account, bucket], values)
    body = ("\n".join(lines) + "\n").encode()
    if len(body) > 1048576:
        raise ValueError("Provider usage state exceeds limit")
    atomic_write(path, body)


def _bucket(data, account, bucket):
    if len(account) != 64 or not account.isalnum() or bucket not in ("single", "bundle", "workshop", "download"):
        raise ValueError("Invalid usage identity")
    return data.setdefault("accounts", {}).setdefault(account, {}).setdefault(bucket, {})


def reserve(root, account, bucket="single"):
    with usage_lock(root) as path:
        data = _read(path)
        state = _bucket(data, account, bucket)
        now = int(time.time())
        remaining = state.get("remaining", -1)
        reset = state.get("reset_epoch", 0)
        if 0 < reset <= now:
            remaining = -1
        if state.get("blocked_until", 0) > now or remaining == 0:
            return False, max(reset, state.get("blocked_until", 0)), 0
        reservations = state.setdefault("reservations", {})
        if len(reservations) >= 2048:
            return False, 0, 0
        state["remaining"] = remaining - 1 if remaining > 0 else -1
        state["attempts"] = state.get("attempts", 0) + 1
        state["event_sequence"] = state.get("event_sequence", 0) + 1
        reservation = state["attempts"]
        reservations[str(reservation)] = {"started_epoch": now, "completed_sequence": 0}
        _write(path, data)
        return True, 0, reservation


def sequence(root, account, bucket="single"):
    with usage_lock(root) as path:
        data = _read(path)
        state = _bucket(data, account, bucket)
        state["event_sequence"] = state.get("event_sequence", 0) + 1
        _write(path, data)
        return state["event_sequence"]


def observe(root, account, remaining, reset_epoch=0, before_probe=0, bucket="single"):
    if not isinstance(remaining, int) or remaining < 0:
        return
    with usage_lock(root) as path:
        data = _read(path)
        state = _bucket(data, account, bucket)
        if before_probe < state.get("last_observation_sequence", 0):
            return False
        reservations = state.setdefault("reservations", {})
        for key, reservation in list(reservations.items()):
            completed = reservation.get("completed_sequence", 0)
            if 0 < completed <= before_probe:
                reservations.pop(key)
        state["remaining"] = max(0, remaining - len(reservations))
        state["reset_epoch"] = int(reset_epoch)
        state["observed_epoch"] = int(time.time())
        state["last_observation_sequence"] = before_probe
        state["blocked_until"] = (reset_epoch if reset_epoch > time.time() else int(time.time()) + 60) if remaining == 0 else 0
        _write(path, data)
        return True


def refund_unsent(root, account, reservation, bucket="single"):
    with usage_lock(root) as path:
        data = _read(path)
        state = _bucket(data, account, bucket)
        if state.setdefault("reservations", {}).pop(str(reservation), None) is None:
            return
        if state.get("remaining", -1) >= 0:
            state["remaining"] += 1
        state["event_sequence"] = state.get("event_sequence", 0) + 1
        _write(path, data)


def complete(root, account, reservation, bucket="single"):
    with usage_lock(root) as path:
        data = _read(path)
        state = _bucket(data, account, bucket)
        entry = state.setdefault("reservations", {}).get(str(reservation))
        if entry is None:
            return
        state["event_sequence"] = state.get("event_sequence", 0) + 1
        entry["completed_sequence"] = state["event_sequence"]
        _write(path, data)
