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

import io
import struct
import zipfile
import time
from pathlib import Path
from sff.network.provider_credentials import atomic_write

MAX_MANIFEST = 64 * 1024 * 1024
MAX_BUNDLE = 128 * 1024 * 1024


def bound_zip_directory(raw):
    if not 22 <= len(raw) <= MAX_BUNDLE:
        raise ValueError("ZIP container size limit")
    lower = max(0, len(raw) - 65557)
    for pos in range(len(raw) - 22, lower - 1, -1):
        if raw[pos:pos + 4] != b"PK\x05\x06":
            continue
        disk, start_disk, count_disk, count, size, offset, comment = struct.unpack_from("<HHHHIIH", raw, pos + 4)
        if pos + 22 + comment != len(raw):
            continue
        if disk or start_disk or not 0 < count <= 4096 or count_disk != count or size > 8 * 1024 * 1024 or offset + size > pos:
            raise ValueError("ZIP directory bounds")
        return
    raise ValueError("Missing ZIP end directory")


def _varint(data, cursor):
    value = 0
    for i in range(10):
        if cursor >= len(data):
            raise ValueError("Truncated manifest varint")
        byte = data[cursor]
        cursor += 1
        if i == 9 and byte > 1:
            raise ValueError("Manifest varint overflow")
        value |= (byte & 127) << (i * 7)
        if not byte & 128:
            if i and not byte:
                raise ValueError("Overlong manifest varint")
            return value, cursor
    raise ValueError("Overlong manifest varint")


def _wire(data, kind, count):
    cursor = 0
    ids = {}
    while cursor < len(data):
        count[0] += 1
        if count[0] > 4_000_000:
            raise ValueError("Manifest field limit")
        tag, cursor = _varint(data, cursor)
        field, wire = tag >> 3, tag & 7
        if not 0 < field <= 0x1fffffff:
            raise ValueError("Invalid manifest field")
        if kind == "metadata" and field <= 9 and wire != 0:
            raise ValueError("Invalid metadata wire type")
        if kind == "file" and field <= 7 and wire != (0 if field in (2, 3) else 2):
            raise ValueError("Invalid file wire type")
        if kind == "chunk" and field <= 5 and wire != (2 if field == 1 else 5 if field == 2 else 0):
            raise ValueError("Invalid chunk wire type")
        if ((kind == "payload" and field == 1) or (kind == "file" and field == 6)
                or (kind == "signature" and field == 1)) and wire != 2:
            raise ValueError("Invalid manifest message wire type")
        if wire == 0:
            value, cursor = _varint(data, cursor)
            if ((kind == "file" and field == 3) or (kind == "chunk" and field in (4, 5))) and value > 0xffffffff:
                raise ValueError("Manifest field integer overflow")
            if kind == "metadata":
                if field in (1, 3, 7, 8, 9) and value > 0xffffffff or field == 4 and value > 1:
                    raise ValueError("Metadata integer overflow")
                if field in (1, 2):
                    if field in ids:
                        raise ValueError("Duplicate manifest identity")
                    ids[field] = value
        elif wire in (1, 5):
            cursor += 8 if wire == 1 else 4
        elif wire == 2:
            length, cursor = _varint(data, cursor)
            if length > len(data) - cursor:
                raise ValueError("Truncated manifest field")
            child = data[cursor:cursor + length]
            if kind == "payload" and field == 1:
                _wire(child, "file", count)
            if kind == "file" and field == 6:
                _wire(child, "chunk", count)
            cursor += length
        else:
            raise ValueError("Unsupported manifest wire type")
        if cursor > len(data):
            raise ValueError("Truncated manifest field")
    return ids


def inspect_manifest(raw, limit=MAX_MANIFEST):
    if not 28 <= len(raw) <= limit:
        raise ValueError("Manifest size out of bounds")
    data = memoryview(raw)
    cursor = 0
    count = [0]
    identity = {}
    for i, (magic, kind) in enumerate(((0x71F617D0, "payload"), (0x1F4812BE, "metadata"), (0x1B81B817, "signature"))):
        if len(data) - cursor < 8:
            raise ValueError("Truncated manifest section")
        marker, length = struct.unpack_from("<II", data, cursor)
        cursor += 8
        if marker != magic or length > len(data) - cursor or i and length > 65536:
            raise ValueError("Invalid manifest section")
        fields = _wire(data[cursor:cursor + length], kind, count)
        if kind == "metadata":
            identity = fields
        cursor += length
    if len(data) - cursor != 4 or struct.unpack_from("<I", data, cursor)[0] != 0x32C415AB:
        raise ValueError("Invalid manifest terminal")
    depot, gid = identity.get(1, 0), identity.get(2, 0)
    if not depot or not gid:
        raise ValueError("Missing manifest identity")
    return depot, gid


def validate_manifest(raw, depot, gid, limit=MAX_MANIFEST):
    if inspect_manifest(raw, limit) != (int(depot), int(gid)):
        raise ValueError("Wrong depot or manifest ID")
    return raw


def safe_bundle_members(archive):
    members = archive.infolist()
    if not 0 < len(members) <= 4096:
        raise ValueError("ZIP member limit")
    total, seen, manifests = 0, set(), set()
    for member in members:
        name = member.filename
        parts = name.rstrip("/").split("/")
        if (not name or len(name.encode("utf-8")) > 1024 or name.startswith("/") or "\\" in name
                or ":" in name or "\0" in name or any(p in ("", ".", "..") or p.endswith((" ", ".")) for p in parts)):
            raise ValueError("Unsafe ZIP member")
        if name.casefold() in seen or member.flag_bits & 1 or ((member.external_attr >> 16) & 0o170000) == 0o120000:
            raise ValueError("Ambiguous or encrypted ZIP member")
        seen.add(name.casefold())
        if name.lower().endswith(".manifest"):
            basename = parts[-1].casefold()
            if basename in manifests:
                raise ValueError("Duplicate manifest member")
            manifests.add(basename)
        if member.file_size > MAX_MANIFEST or member.compress_size > MAX_BUNDLE or member.compress_type not in (zipfile.ZIP_STORED, zipfile.ZIP_DEFLATED):
            raise ValueError("ZIP entry bounds")
        total += member.file_size
        if total > 256 * 1024 * 1024:
            raise ValueError("ZIP expanded size limit")
    return members


def decode_exact(raw, depot, gid):
    if len(raw) > MAX_BUNDLE:
        raise ValueError("Manifest container too large")
    if raw[:4] == struct.pack("<I", 0x71F617D0):
        return validate_manifest(raw, depot, gid)
    bound_zip_directory(raw)
    with zipfile.ZipFile(io.BytesIO(raw)) as archive:
        expected = f"{int(depot)}_{int(gid)}.manifest"
        members = safe_bundle_members(archive)
        matches = [m for m in members if not m.is_dir() and m.filename.rsplit("/", 1)[-1] == expected]
        # Steam CDN ZIP containers may name their sole payload differently.
        if not matches and len(members) == 1 and not members[0].is_dir():
            matches = members
        if len(matches) != 1:
            raise ValueError("Exact manifest absent from ZIP")
        return validate_manifest(archive.read(matches[0]), depot, gid)


def read_valid(path, depot, gid):
    try:
        path = Path(path)
        if path.stat().st_size > MAX_MANIFEST:
            return None
        return validate_manifest(path.read_bytes(), depot, gid)
    except (OSError, ValueError):
        return None


def publish_manifest(directory, raw, depot, gid):
    data = decode_exact(raw, depot, gid)
    target = Path(directory) / f"{int(depot)}_{int(gid)}.manifest"
    if read_valid(target, depot, gid) is None:
        for attempt in range(4):
            try:
                atomic_write(target, data)
                break
            except PermissionError:
                if read_valid(target, depot, gid) is not None:
                    break
                if attempt == 3:
                    raise
                time.sleep(0.01)
    return target
