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

"""Wizard for migrating data written by the old SteaMidra install."""

import logging
import threading

from PyQt6.QtCore import QObject, pyqtSignal
from PyQt6.QtWidgets import (
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QLabel,
    QPushButton,
    QTextBrowser,
    QVBoxLayout,
    QWidget,
    QScrollArea,
)

from sff.core.utils import sff_data_dir
from sff.migration import discover, engine, state

logger = logging.getLogger(__name__)


def selected_ids(findings: list[discover.Finding], checked: set[str]) -> list[str]:
    """Only findings the user checked and that are ready will run."""
    ready = {f.id for f in findings if f.state == "ready"}
    return [f.id for f in findings if f.id in checked and f.id in ready]


def should_mark_completed(results: list[engine.Result]) -> bool:
    """A run with no successes still needs the startup offer next launch."""
    return any(result.ok for result in results)


class _DiscoveryWorker(QObject):
    finished = pyqtSignal(list)


def _run_discovery(worker: _DiscoveryWorker) -> None:
    try:
        findings = discover.discover_all()
    except Exception as exc:
        logger.warning("Migration discovery failed: %s", exc)
        findings = []
    worker.finished.emit(findings)


class MigrationDialog(QDialog):
    log_line = pyqtSignal(str)
    apply_finished = pyqtSignal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Migrate from SteaMidra")
        self.setMinimumSize(620, 480)
        self._findings: list[discover.Finding] = []
        self._checks: dict[str, QCheckBox] = {}

        layout = QVBoxLayout(self)
        layout.addWidget(QLabel(
            "NeoMidra found data from an older install. Nothing changes until you choose Apply."
        ))

        self._items = QWidget(self)
        self._items_layout = QVBoxLayout(self._items)
        scroll = QScrollArea(self)
        scroll.setWidgetResizable(True)
        scroll.setWidget(self._items)
        layout.addWidget(scroll, stretch=1)

        self._log = QTextBrowser(self)
        self._log.setMinimumHeight(110)
        layout.addWidget(self._log)

        self._delete_originals = QCheckBox("Delete originals after verification", self)
        self._delete_originals.setChecked(False)
        layout.addWidget(self._delete_originals)

        buttons = QHBoxLayout()
        self._dry_btn = QPushButton("Dry run", self)
        self._apply_btn = QPushButton("Apply selected", self)
        self._later_btn = QPushButton("Remind me later", self)
        buttons.addWidget(self._dry_btn)
        buttons.addWidget(self._apply_btn)
        buttons.addStretch(1)
        buttons.addWidget(self._later_btn)
        layout.addLayout(buttons)

        self._dry_btn.clicked.connect(self._on_dry_run)
        self._apply_btn.clicked.connect(self._on_apply)
        self._later_btn.clicked.connect(self._on_later)
        self.log_line.connect(self._append_log)
        self.apply_finished.connect(self._on_finished)

    def set_findings(self, findings: list[discover.Finding]) -> None:
        self._findings = findings
        while self._items_layout.count():
            item = self._items_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self._checks.clear()
        for finding in findings:
            label = f"{finding.summary}"
            if finding.state != "ready":
                label += f" ({finding.state})"
            check = QCheckBox(label, self._items)
            check.setChecked(finding.state == "ready")
            check.setEnabled(finding.state == "ready")
            self._checks[finding.id] = check
            self._items_layout.addWidget(check)
            self._items_layout.addWidget(QLabel(f"  {engine.preview(finding)}", self._items))

    def _checked(self) -> set[str]:
        return {key for key, check in self._checks.items() if check.isChecked()}

    def _append_log(self, line: str) -> None:
        self._log.append(line)

    def _on_dry_run(self) -> None:
        for finding in self._findings:
            if finding.id in selected_ids(self._findings, self._checked()):
                self._append_log(engine.preview(finding))

    def _on_apply(self) -> None:
        ids = selected_ids(self._findings, self._checked())
        if not ids:
            self._append_log("Nothing selected.")
            return
        selected = [f for f in self._findings if f.id in ids]
        self._dry_btn.setEnabled(False)
        self._apply_btn.setEnabled(False)
        threading.Thread(
            target=self._apply_worker,
            args=(selected, self._delete_originals.isChecked()),
            name="sff-migration-apply",
            daemon=True,
        ).start()

    def _apply_worker(self, selected: list[discover.Finding], delete_originals: bool) -> None:
        try:
            results = engine.run(
                selected,
                delete_originals=delete_originals,
                log=self.log_line.emit,
            )
            engine.write_report(results, sff_data_dir() / "migration_report.txt")
            if should_mark_completed(results):
                state.mark_completed()
            else:
                logger.warning("No migration step succeeded; keeping the startup offer")
        except Exception as exc:
            logger.warning("Migration apply failed: %s", exc)
            results = [engine.Result("apply", False, str(exc))]
        self.apply_finished.emit(results)

    def _on_finished(self, results: list[engine.Result]) -> None:
        self._append_log("Done. See migration_report.txt. Restart NeoMidra to use migrated settings.")
        self._apply_btn.setText("Close")
        self._apply_btn.setEnabled(True)
        self._apply_btn.clicked.disconnect()
        self._apply_btn.clicked.connect(self.accept)

    def _on_later(self) -> None:
        state.set_dismissed()
        self.reject()


def offer_if_needed(window) -> None:
    """Start a guarded background discovery and show the dialog if warranted."""
    if state.is_completed() or state.is_dismissed():
        return
    worker = _DiscoveryWorker()

    def on_found(findings: list[discover.Finding]) -> None:
        if not findings:
            return
        dialog = MigrationDialog(window)
        dialog.set_findings(findings)
        dialog.show()
        window._migration_dialog = dialog

    worker.finished.connect(on_found)
    thread = threading.Thread(
        target=_run_discovery, args=(worker,), name="sff-migration-discovery", daemon=True
    )
    thread.start()
    window._migration_discovery = (worker, thread)
