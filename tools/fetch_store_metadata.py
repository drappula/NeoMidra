#!/usr/bin/env python3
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
"""Fetch the store_metadata seed files into the repo checkout.

The app refreshes these at runtime, but packaged builds bundle the folder
as an offline seed so a first launch without internet still resolves game
names. CI runs this before the build steps; the files are gitignored.
Stdlib only, best effort: a failed file is a warning, not a build break.
"""
import gzip
import json
import sys
import urllib.request
from pathlib import Path

# Same URLs as sff/game_list_fallback.py; kept literal so this script
# never imports the app package.
FILES = {
    "games.json": [
        "https://raw.githubusercontent.com/SteamTools-Team/GameList/refs/heads/main/games.json",
    ],
    "games_appid.json": [
        "https://raw.githubusercontent.com/jsnli/steamappidlist/refs/heads/master/data/games_appid.json",
    ],
    "software_appid.json": [
        "https://raw.githubusercontent.com/jsnli/steamappidlist/refs/heads/master/data/software_appid.json",
    ],
    "dlc_appid.json": [
        "https://cdn.jsdelivr.net/gh/jsnli/steamappidlist@master/data/dlc_appid.json",
    ],
    "ryuu_flags.json": [
        "https://generator.ryuu.lol/files/games.json",
    ],
}


def _compact_ryuu_flags(data):
    """Ryuu's 50 MB dump is only needed here for two booleans per appid."""
    return {
        str(item["appid"]): [bool(item.get("drm")), bool(item.get("nsfw"))]
        for item in data
        if isinstance(item, dict) and item.get("appid")
    }


TRANSFORMS = {"ryuu_flags.json": _compact_ryuu_flags}


def _write_gz(dest: Path) -> None:
    """Ship a compressed copy beside each plain seed for packaged builds."""
    gz = Path(str(dest) + ".gz")
    tmp = Path(str(gz) + ".tmp")
    tmp.write_bytes(gzip.compress(dest.read_bytes(), mtime=0))
    tmp.replace(gz)


def main() -> int:
    out_dir = Path(sys.argv[1]) if len(sys.argv) > 1 else Path(__file__).resolve().parent.parent / "store_metadata"
    out_dir.mkdir(parents=True, exist_ok=True)
    failed = []
    for name, urls in FILES.items():
        dest = out_dir / name
        if dest.exists() and dest.stat().st_size > 0:
            print(f"{name}: already present ({dest.stat().st_size} bytes), keeping")
            _write_gz(dest)
            continue
        for url in urls:
            try:
                req = urllib.request.Request(url, headers={"User-Agent": "NeoMidra/6.6"})
                with urllib.request.urlopen(req, timeout=60) as resp:
                    data = resp.read()
                parsed = json.loads(data)  # reject HTML error pages saved as .json
                if name in TRANSFORMS:
                    data = json.dumps(TRANSFORMS[name](parsed), separators=(",", ":")).encode("utf-8")
                tmp = dest.with_suffix(".tmp")
                tmp.write_bytes(data)
                tmp.replace(dest)
                _write_gz(dest)
                print(f"{name}: {len(data)} bytes")
                break
            except Exception as e:
                print(f"{name}: {url} failed ({e})", file=sys.stderr)
        else:
            failed.append(name)
    if failed:
        print(f"WARNING: no seed for {', '.join(failed)}; builds ship without them", file=sys.stderr)
    return 0


if __name__ == "__main__":
    sys.exit(main())
