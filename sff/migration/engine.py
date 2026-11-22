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

"""Ordered, failure-isolated application of migration findings."""

import logging
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from sff.migration import (
    discover,
    drive_migrate,
    local_data,
    rclone_migrate,
)

logger = logging.getLogger(__name__)

_ORDER = ("data-file", "local-backup", "rclone-backup", "drive-backup")


@dataclass
class Result:
    finding_id: str
    ok: bool
    message: str


def preview(finding: discover.Finding) -> str:
    if finding.apply_kind == "move":
        return f"move {finding.source} -> {finding.destination}"
    if finding.apply_kind == "rename":
        return f"rename {finding.source or finding.id} -> {finding.destination}"
    return f"copy {finding.source} -> {finding.destination}"


def apply(finding: discover.Finding, *, delete_originals: bool = False) -> Result:
    if finding.state == "needs-credentials":
        return Result(finding.id, False, "sign in to Google Drive first")
    if finding.state == "already-migrated":
        return Result(finding.id, True, "already migrated")
    try:
        if finding.id == discover.SETTINGS_PAIR_ID:
            ok, message = _apply_settings_pair(finding)
        elif finding.kind in ("data-file", "local-backup"):
            ok, message = local_data.copy_local_item(
                Path(finding.source), Path(finding.destination), replace=False
            )
        elif finding.kind == "rclone-backup":
            ok, message = _apply_rclone(finding, delete_originals=delete_originals)
        elif finding.kind == "drive-backup":
            ok, message = drive_migrate.migrate_drive(discover._drive_service())
        else:
            ok, message = False, f"unknown finding kind: {finding.kind}"
    except Exception as exc:
        logger.warning("Migration step %s failed: %s", finding.id, exc)
        return Result(finding.id, False, str(exc))
    return Result(finding.id, ok, message)


def _apply_settings_pair(finding: discover.Finding) -> tuple[bool, str]:
    source_dir = Path(finding.source)
    target_dir = Path(finding.destination)
    outcomes = []
    for name in sorted(local_data.settings_pair_ids):
        source = source_dir / name
        if source.exists():
            outcomes.append(local_data.copy_local_item(source, target_dir / name, replace=True))
    if not outcomes:
        return False, "no settings to migrate"
    messages = [message for _, message in outcomes]
    return all(ok for ok, _ in outcomes), ", ".join(messages)


def _apply_rclone(finding: discover.Finding, *, delete_originals: bool) -> tuple[bool, str]:
    from sff.cloud.rclone_binary import ensure_rclone_exe

    exe = ensure_rclone_exe()
    if not exe:
        return False, "rclone executable not found"
    return rclone_migrate.migrate_rclone(
        str(exe), finding.source, finding.destination,
        delete_originals=delete_originals,
    )


def run(
    findings: list[discover.Finding],
    *,
    delete_originals: bool = False,
    log=print,
) -> list[Result]:
    results: list[Result] = []
    for kind in _ORDER:
        for finding in findings:
            if finding.kind != kind:
                continue
            log(f"[{kind}] {preview(finding)}")
            try:
                result = apply(finding, delete_originals=delete_originals)
            except Exception as exc:
                logger.warning("Migration step %s raised: %s", finding.id, exc)
                result = Result(finding.id, False, str(exc))
            results.append(result)
            log(f"  [{'OK' if result.ok else 'FAIL'}] {result.message}")
    return results


def write_report(results: list[Result], report_path: Path) -> None:
    lines = [
        f"NeoMidra migration report at {datetime.now().isoformat(timespec='seconds')}",
        "Restart NeoMidra to use migrated settings.",
        "",
    ]
    for result in results:
        tag = "OK" if result.ok else "FAIL"
        lines.append(f"[{tag}] {result.finding_id}: {result.message}")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    logger.info("Wrote migration report to %s", report_path)
