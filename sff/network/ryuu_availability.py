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

"""Freshness check for Ryuu manifests used by the Simple UI choice screen."""

import re

_MANIFEST_RE = re.compile(r"^(\d+)_(\d+)\.manifest$")


def evaluate_manifest_info(data):
    """Classify a Ryuu manifestinfo response.

    Returns one of ``current``, ``outdated``, ``missing``, ``unknown``.
    A stored manifest is outdated when its ID differs from the one Ryuu
    reports for that depot, mirroring the comparison on Ryuu's site.
    """
    if not isinstance(data, dict) or not data:
        return "unknown"
    if data.get("status") == "warming":
        return "unknown"
    if data.get("error") and not data.get("branch_manifests"):
        return "unknown"

    branches = data.get("branch_manifests")
    if not isinstance(branches, dict) or not branches:
        return "missing"

    branch = data.get("default_branch") or "public"
    if branch not in branches:
        branch = next(iter(branches))
    info = branches.get(branch) or {}
    depots = info.get("depots") or {}
    files = info.get("files") or []
    if not isinstance(depots, dict) or not isinstance(files, list):
        return "unknown"
    if not files:
        return "missing"

    for filename in files:
        match = _MANIFEST_RE.match(str(filename))
        if not match:
            continue
        depot_id, manifest_id = match.group(1), match.group(2)
        latest = depots.get(depot_id)
        if latest is not None and str(latest) != manifest_id:
            return "outdated"
    return "current"
