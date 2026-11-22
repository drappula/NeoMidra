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
import logging
import re
import sys
from pathlib import Path

from PyQt6.QtCore import QByteArray, QEasingCurve, QEvent, QObject, QPropertyAnimation, QThread, QTimer, QUrl, Qt, pyqtSignal
from PyQt6.QtGui import QColor, QPixmap, QTextCursor
from PyQt6.QtWebChannel import QWebChannel
from PyQt6.QtWebEngineCore import QWebEngineSettings
from PyQt6.QtWebEngineWidgets import QWebEngineView
from PyQt6.QtWidgets import (
    QApplication,
    QFileDialog,
    QGraphicsOpacityEffect,
    QLabel,
    QMainWindow,
    QMessageBox,
    QVBoxLayout,
    QWidget,
)

from sff.gui.log_window import GlobalLogWindow, QtLogHandler
from sff.gui.themes import THEMES, theme_background
from sff.i18n import T

# Import preserver at module level so its dependency imports run
# during Python's single-threaded import phase, not inside a background
# thread where importlib concurrency can race with QtWebEngine init.
try:
    from sff.manifest_watcher.preserver import start_watcher as _start_watcher
except Exception:
    _start_watcher = None

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
logger = logging.getLogger(__name__)


class StreamEmitter(QObject):
    text_written = pyqtSignal(str)

    def write(self, text):
        if text:
            self.text_written.emit(text)

    def flush(self):
        pass


class GenericWorker(QObject):
    finished = pyqtSignal(object)
    error = pyqtSignal(str)

    def __init__(self, func):
        super().__init__()
        self.func = func

    def run(self):
        try:
            result = self.func()
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))
            self.finished.emit(None)


class SFFMainWindow(QMainWindow):
    # A9 startup self-update: carries (version, release_notes_markdown) from
    # the background check thread back to the GUI thread.
    self_update_ready = pyqtSignal(str, str)

    @staticmethod
    def _setting_default_on(raw):
        # "default ON" parsing shared by close_to_tray and auto_update_check:
        # unset/empty -> True; bool -> as-is; strings disable only on
        # false/0/no/off (case-insensitive).
        if raw is None or raw == "":
            return True
        if isinstance(raw, bool):
            return raw
        return str(raw).strip().lower() not in ("false", "0", "no", "off")

    def __init__(self, ui, steam_path):
        super().__init__()
        self.ui = ui
        self.steam_path = steam_path
        from sff.core.storage.settings import get_setting
        from sff.core.structs import Settings as _S
        _saved_theme = get_setting(_S.THEME)
        self._current_theme = _saved_theme if (_saved_theme and _saved_theme in THEMES) else "gold"
        self._music_muted = False
        self._last_web_stdout_time = 0.0
        # Batched log forwarding to the web UI. Each emit crosses the
        # C++/JS boundary via QtWebChannel; under load (parallel
        # manifest downloads, DDMod stdout, debug logging) the per-line
        # emit was queueing tens of thousands of QString allocations
        # that QtWebEngine retains in its renderer process for tens of
        # seconds. Batched flush every 100ms means at most 10 messages
        # per second cross the boundary regardless of producer rate;
        # the DEBUG drop below 200 buffered lines keeps the burst
        # bounded if a consumer (the Python-side worker) outpaces the
        # 100ms flush.
        self._web_log_buffer: list[str] = []
        self._web_log_buffer_max = 200
        self._web_log_dropped = 0
        # Same idea on the Qt-side log surfaces (the dockable
        # GlobalLogWindow and the legacy menubar QTextEdit). Each
        # print() from the worker thread used to fire the signal
        # synchronously and run insertHtml + 2 moveCursor calls per
        # line on the GUI thread. The Steam-option download path
        # prints hundreds of lines per depot and that locked up the
        # whole window for the duration. Now we buffer and drain
        # every 100ms so a print burst becomes one batched insert.
        self._qt_log_buffer: list[str] = []
        self._qt_log_buffer_max = 400
        self._qt_log_dropped = 0
        from PyQt6.QtCore import QTimer as _QTimer
        self._web_log_flush_timer = _QTimer(self)
        self._web_log_flush_timer.setInterval(250)
        self._web_log_flush_timer.timeout.connect(self._flush_web_log_buffer)
        self._web_log_flush_timer.start()
        self._qt_log_flush_timer = _QTimer(self)
        self._qt_log_flush_timer.setInterval(250)
        self._qt_log_flush_timer.timeout.connect(self._flush_qt_log_buffer)
        self._qt_log_flush_timer.start()
        self._game_list = []
        self._stream_emitter = StreamEmitter()
        self._log_window = GlobalLogWindow(self)
        self._log_handler = QtLogHandler()
        self._log_handler.setFormatter(
            __import__('logging').Formatter("%(name)s — %(message)s")
        )
        self._log_handler.setLevel(__import__('logging').DEBUG)
        self._log_handler.record_emitted.connect(self._log_window.append_record)
        self._log_handler.record_emitted.connect(self._forward_log_to_web)
        __import__('logging').getLogger().addHandler(self._log_handler)
        self._stream_emitter.text_written.connect(self._forward_stdout_to_web)
        self._stream_emitter.text_written.connect(self._buffer_qt_log)
        self.self_update_ready.connect(self._show_self_update_dialog)
        self._worker = None
        self._worker_thread = None
        self._warned_lumacore_pair = None
        self._lumacore_update_dlg = None
        from sff.core.strings import VERSION
        self.setWindowTitle(f"NeoMidra ({VERSION})")
        self.setMinimumSize(960, 700)
        geom = get_setting(_S.WINDOW_GEOMETRY)
        if geom:
            try:
                self.restoreGeometry(QByteArray.fromHex(str(geom).encode()))
            except Exception:
                self.resize(1020, 780)
        else:
            self.resize(1020, 780)
        from sff.gui.gui_prompts import update_parent
        update_parent(self)
        central = QWidget()
        self.setCentralWidget(central)
        root_layout = QVBoxLayout(central)
        root_layout.setContentsMargins(0, 0, 0, 0)
        root_layout.setSpacing(0)
        central.installEventFilter(self)

        self._tb_buttons = None
        self._tb_max_btn = None

        # ── LumaCore status banner (hidden until a poll finds missing TOML) ──
        self._lumacore_banner = QLabel()
        self._lumacore_banner.setObjectName("LumaCoreStatusBanner")
        self._lumacore_banner.setVisible(False)
        self._lumacore_banner.setWordWrap(True)
        self._lumacore_banner.setStyleSheet(
            "QLabel#LumaCoreStatusBanner {"
            " background-color: #5c3c0e;"
            " color: #f0d080;"
            " padding: 6px 12px;"
            " font-size: 12px;"
            " border-bottom: 1px solid #7a5018;"
            "}"
        )
        root_layout.addWidget(self._lumacore_banner)

        # Download tracking is shared by the web UI; it used to be created
        # with the classic tabs, which no longer exist.
        from sff.downloads.download_manager import DownloadManager
        self._download_manager = DownloadManager()
        self.ui.download_manager = self._download_manager

        # ── Web UI ──
        self._web_view = QWebEngineView()
        self._web_index_path = None
        self._ui_mode = "simple"
        # Mark the view as opaque so Qt's drag/resize/paint pipeline skips
        # the parent-erase step under it. Without this, every drag tick on
        # Windows DWM hands the compositor a frame where the parent gets
        # erased to the platform default background under the WebEngine
        # surface for one frame before the renderer's texture lands on top,
        # producing the brief white / checker flash users see during drag,
        # download start, and theme switches. The flash is worse on dark
        # themes because the contrast is higher.
        # Windows-only. On Linux these attributes interact badly with
        # X11 + Mesa compositors and the page doesnt paint. 6.2.3
        # didnt set them and rendered fine on Mint, so leave the
        # default Qt opaque painting for Linux.
        if sys.platform == "win32":
            try:
                from PyQt6.QtCore import Qt as _Qt
                self._web_view.setAttribute(_Qt.WidgetAttribute.WA_OpaquePaintEvent, True)
                self._web_view.setAttribute(_Qt.WidgetAttribute.WA_NoSystemBackground, True)
                self._web_view.setAutoFillBackground(False)
            except Exception:
                pass
        root_layout.addWidget(self._web_view)

        self._web_channel = QWebChannel()
        from sff.gui.web_bridge import WebBridge
        self._web_bridge = WebBridge(ui=ui, steam_path=steam_path, parent=self)
        self._web_bridge.lc_version_checked.connect(self._on_lumacore_version_checked)
        self._web_channel.registerObject("bridge", self._web_bridge)
        self._web_view.page().setWebChannel(self._web_channel)
        # Allow loading Steam CDN images from local file:// page
        self._web_view.page().settings().setAttribute(
            QWebEngineSettings.WebAttribute.LocalContentCanAccessRemoteUrls, True
        )
        # Cap the Chromium HTTP cache so a long session doesn't balloon.
        try:
            from PyQt6.QtWebEngineCore import QWebEngineProfile
            profile = self._web_view.page().profile()
            # Chromium disk-caches our file:// js/css and happily serves the
            # stale copy after a code update, so the webui can never pick up
            # changes. It's all local; caching buys nothing. NoHttpCache must
            # be set before the first navigation; clearHttpCache removes the
            # stale entries a previous persistent-profile session left behind.
            try:
                profile.setHttpCacheType(QWebEngineProfile.HttpCacheType.NoHttpCache)
            except Exception:
                pass
            profile.clearHttpCache()
        except Exception:
            pass
        self._web_view.page().settings().setAttribute(
            QWebEngineSettings.WebAttribute.Accelerated2dCanvasEnabled, True
        )
        self._web_view.page().settings().setAttribute(
            QWebEngineSettings.WebAttribute.WebGLEnabled, True
        )
        self._web_view.page().settings().setAttribute(
            QWebEngineSettings.WebAttribute.ShowScrollBars, True
        )
        self._web_view.page().settings().setAttribute(
            QWebEngineSettings.WebAttribute.ErrorPageEnabled, False
        )
        self._web_view.page().renderProcessTerminated.connect(self._on_render_crash)
        self._install_web_splash()
        # Retained as a constant: log-forwarding and GPU guards read it.
        self._web_ui_active = True

        # LumaCore status banner poller. Reads <steam>\lumacore\status.json
        # every 2 s and shows a banner when the TOML pattern file is missing
        # for either steamclient or steamui. Parented to self so the timer
        # is cleaned up when the window closes.
        try:
            from sff.lumacore.status_banner import StatusBannerPoller
            self._status_poller = StatusBannerPoller(steam_path, parent=self)
            self._status_poller.unavailable.connect(self._show_lumacore_banner)
            self._status_poller.cleared.connect(self._hide_lumacore_banner)
        except Exception:
            self._status_poller = None
            logger.exception("Failed to create LumaCore status banner poller")

        # Manifest preservation watcher. The staging dir under
        # <sff_data>/manifests/ already holds every manifest NeoMidra has
        # downloaded. The watcher checks the two Steam-side caches that get
        # cleared on game uninstall (<steam>/depotcache and
        # <steam>/config/depotcache) and copies the manifest back from the
        # staging dir if a file goes missing. No backup tree, no startup walk;
        # the staging dir IS the backup.
        try:
            import threading as _threading

            def _start_manifest_preserver():
                if _start_watcher is not None:
                    try:
                        _start_watcher(self.steam_path)
                    except Exception:
                        pass

            _threading.Thread(
                target=_start_manifest_preserver,
                name="sff-manifest-preserver-init",
                daemon=True,
            ).start()
        except Exception:
            pass
        _should_save = _saved_theme is None or _saved_theme in THEMES
        self._set_theme(self._current_theme, save=_should_save)
        saved_mode = get_setting(_S.UI_MODE)
        self._ui_mode = str(saved_mode) if saved_mode in ("simple", "advanced") else "simple"
        if saved_mode not in ("simple", "advanced"):
            from sff.core.storage.settings import set_setting as _set_setting
            _set_setting(_S.UI_MODE, self._ui_mode)
        self._web_view.setVisible(True)
        self._load_web_ui()
        self._tray = None
        self._tray_hide_notified = False
        self._save_watcher_timer = QTimer(self)
        self._save_watcher_timer.timeout.connect(self._run_background_save_watcher)
        self._start_save_watcher()

        # 6.2.6: surface a leftover updater log if the previous launch's
        # in-place update bat hit an error. The bat runs headless, so a
        # robocopy failure (locked _internal\, antivirus, partial copy)
        # otherwise dies silently and the user keeps running the old
        # build without knowing why. Cleanup the log after surfacing so
        # subsequent launches don't re-warn.
        QTimer.singleShot(2 * 1000, self._surface_stale_updater_log)
        if sys.platform == "win32":
            QTimer.singleShot(3000, self._check_lumacore_update_on_startup)

    def _surface_stale_updater_log(self):
        try:
            from pathlib import Path
            import sys
            if not getattr(sys, "frozen", False):
                return
            app_dir = Path(sys.executable).resolve().parent

            # Sweep leftovers from a previous in-place update. The bat
            # cleans these up on success AND failure now, but a user who
            # rebooted mid-update, or who hit Ctrl-C on the headless cmd
            # window, can still leave them on disk. Reported case: a
            # 6.2.5 installer ran, the bat copied the new files, the
            # user rebooted before the bat reached its cleanup step,
            # and the next launch saw `tmp_update\` (a full copy of the
            # build the user had just upgraded to) plus `update.zip`
            # sitting next to the EXE. The leftovers don't break
            # anything but they're confusing and waste a few hundred MB.
            for stale_name in ("tmp_update", "update.zip", "update.rar"):
                stale_path = app_dir / stale_name
                if not stale_path.exists():
                    continue
                try:
                    if stale_path.is_dir():
                        import shutil as _shutil
                        _shutil.rmtree(stale_path, ignore_errors=True)
                    else:
                        stale_path.unlink()
                    logger.info("updater leftover swept: %s", stale_path.name)
                except OSError as exc:
                    logger.debug("could not sweep updater leftover %s: %s",
                                 stale_path, exc)

            log_path = app_dir / "tmp_updater.log"
            if not log_path.exists():
                return
            text = ""
            try:
                text = log_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                pass
            failed = "FAIL" in text or "WARN" in text
            try:
                log_path.unlink()
            except OSError:
                pass
            if not text:
                return
            level = "warning" if failed else "info"
            tail = "\n".join(text.strip().splitlines()[-12:])
            msg = "Last in-place update reported an issue:\n\n" + tail if failed \
                  else "Update applied. Last log:\n\n" + tail
            try:
                logger.warning("updater log (%s):\n%s", level, tail) if failed \
                    else logger.info("updater log:\n%s", tail)
            except Exception:
                pass
            if failed:
                try:
                    from PyQt6.QtWidgets import QMessageBox
                    QMessageBox.warning(self, "NeoMidra update — issue", msg)
                except Exception:
                    pass
        except Exception:
            logger.debug("_surface_stale_updater_log crashed", exc_info=True)

    def _set_ui_mode(self, mode):
        """Persist a UI mode and apply it to the already-loaded page."""
        if mode not in ("simple", "advanced"):
            logger.warning("Ignoring unknown UI mode %r", mode)
            return
        self._ui_mode = mode
        from sff.core.storage.settings import set_setting
        from sff.core.structs import Settings as _S
        set_setting(_S.UI_MODE, mode)
        script = "window.SimpleUI && window.SimpleUI.syncUIMode({})".format(
            "'advanced'" if mode == "advanced" else "'simple'"
        )
        self._web_view.page().runJavaScript(script)
        logger.debug("UI mode set to %s", mode)

    def _load_web_ui(self):
        """Load index.html into the QWebEngineView."""
        if getattr(sys, 'frozen', False):
            webui_dir = Path(sys._MEIPASS) / "sff" / "webui"
        else:
            webui_dir = Path(__file__).resolve().parent.parent / "webui"

        self._web_index_path = webui_dir / "index.html"
        if self._web_index_path.exists():
            self._web_view.setUrl(QUrl.fromLocalFile(str(self._web_index_path)))
        else:
            import logging
            logging.getLogger(__name__).error(
                "Web UI not found at %s", self._web_index_path
            )

    # ── Web UI splash overlay ────────────────────────────────────
    #
    # QtWebEngine paints a white surface for a few hundred ms between widget
    # show and the first frame from the renderer. The splash sits on top of
    # the QWebEngineView until index.html signals loadFinished(True), then
    # fades out over 150 ms. The label is parented to the view (not the
    # main window) so it does not register as a separate top-level window
    # or earn a taskbar entry.

    def _install_web_splash(self):
        # Linux: skip splash overlay entirely. The QLabel sitting on top
        # of the QWebEngineView interacts badly with Mesa-on-X11 surface
        # composition and leaves users (Sc0rthyn on Mint, Glitch on Mint)
        # staring at the splash because the fade-out doesnt fire when the
        # GPU swap chain is in software fallback. 6.2.3 didn't have a
        # splash and worked fine — keeping the same default.
        if sys.platform != "win32":
            self._web_splash = None
            self._web_splash_anim = None
            self._web_splash_effect = None
            return

        bg_hex = theme_background(self._current_theme)

        # QtWebEngine paints white before the page is up. setBackgroundColor
        # on the page plus an opaque widget background sheet means the
        # transition under the splash matches the theme.
        try:
            self._web_view.page().setBackgroundColor(QColor(bg_hex))
        except Exception:
            pass
        self._web_view.setStyleSheet(f"background-color: {bg_hex};")

        splash = QLabel(self._web_view)
        splash.setObjectName("WebSplashOverlay")
        splash.setAlignment(Qt.AlignmentFlag.AlignCenter)
        splash.setStyleSheet(
            f"QLabel#WebSplashOverlay {{ background-color: {bg_hex}; }}"
        )
        splash.setAutoFillBackground(True)

        for candidate in ("NeoMidra.png", "NeoMidra.ico"):
            try:
                from sff.core.utils import root_folder as _root_folder
                logo_path = _root_folder() / candidate
            except Exception:
                logo_path = Path(candidate)
            if logo_path.exists():
                pix = QPixmap(str(logo_path))
                if not pix.isNull():
                    splash.setPixmap(pix.scaled(
                        256, 256,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    ))
                    break

        splash.resize(self._web_view.size())
        splash.raise_()
        splash.show()

        self._web_splash = splash
        self._web_splash_anim = None
        self._web_splash_effect = None

        # Keep the splash sized to the view across resizes.
        self._web_view.installEventFilter(self)

        self._web_view.loadFinished.connect(self._on_web_view_load_finished)

    def _on_web_view_load_finished(self, ok: bool):
        if not ok:
            self._web_view.setHtml(
                "<html><body style='background:#1a1a1a;color:#ccc;display:flex;"
                "align-items:center;justify-content:center;height:100vh;"
                "font-family:sans-serif;text-align:center'>"
                "<div><h2 style='color:#f0c040'>NeoMidra UI failed to load</h2>"
                "<p>Try restarting NeoMidra.</p></div>"
                "</body></html>"
            )
        self.dismiss_splash()
        if ok:
            self._maybe_self_update_on_startup()

    def _on_render_crash(self, status):
        import logging
        logger = logging.getLogger(__name__)
        logger.warning("QWebEngine render process crashed (status=%s), reloading once", status)
        try:
            self._install_web_splash()
            self._web_view.reload()
        except Exception:
            pass

    def dismiss_splash(self):
        splash = getattr(self, "_web_splash", None)
        if splash is None or not splash.isVisible():
            return

        effect = QGraphicsOpacityEffect(splash)
        effect.setOpacity(1.0)
        splash.setGraphicsEffect(effect)

        anim = QPropertyAnimation(effect, b"opacity", splash)
        anim.setDuration(150)
        anim.setStartValue(1.0)
        anim.setEndValue(0.0)
        anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        def _on_finished():
            try:
                splash.hide()
                splash.setGraphicsEffect(None)
            finally:
                self._web_splash_anim = None
                self._web_splash_effect = None

        anim.finished.connect(_on_finished)
        # Hold strong refs; the animation and effect die with the splash if
        # the user closes the window mid-fade.
        self._web_splash_effect = effect
        self._web_splash_anim = anim
        anim.start()

    # ── A9 startup self-update check ────────────────────────────

    def _maybe_self_update_on_startup(self):
        """Run the self-update check once at launch when the user enabled
        'Check for updates on startup'. The network call runs off the GUI
        thread; SelfUpdateDialog is shown via the queued signal."""
        if getattr(self, "_startup_update_checked", False):
            return
        self._startup_update_checked = True
        if getattr(self, "_quitting", False):
            return
        if not self._self_update_enabled():
            return
        logger.debug("startup self-update check scheduled")
        import threading
        threading.Thread(
            target=self._self_update_check_thread,
            name="sff-self-update-check",
            daemon=True,
        ).start()

    def _maybe_offer_migration(self):
        """Offer the SteaMidra migration wizard once at launch."""
        if getattr(self, "_migration_offer_checked", False):
            return
        self._migration_offer_checked = True
        try:
            from sff.gui.dialogs.migration_dialog import offer_if_needed

            offer_if_needed(self)
        except Exception:
            logger.warning("Could not start migration discovery", exc_info=True)

    def _self_update_enabled(self):
        try:
            from sff.core.storage.settings import get_setting
            from sff.core.structs import Settings
            return self._setting_default_on(get_setting(Settings.AUTO_UPDATE_CHECK))
        except Exception:
            return True

    def _self_update_check_thread(self):
        try:
            from sff.updater import Updater
            from sff.core.storage.settings import get_setting
            from sff.core.structs import Settings
            if getattr(self, "_quitting", False):
                return
            is_newer, release = Updater.update_available()
            latest = (release or {}).get("tag_name", "") if release else ""
            if not (is_newer and latest):
                return
            skipped = get_setting(Settings.LAST_SKIPPED_VERSION)
            if skipped and str(skipped) == latest:
                return
            # Prefer the body already returned by update_available(); only
            # hit the tag endpoint if it's missing.
            notes = ""
            if isinstance(release, dict):
                body = release.get("body")
                if isinstance(body, str):
                    notes = body
            if not notes:
                try:
                    notes = Updater.fetch_release_notes(latest) or ""
                except Exception:
                    notes = ""
            if getattr(self, "_quitting", False):
                return
            self.self_update_ready.emit(latest, notes)
        except Exception as exc:
            logger.warning("startup self-update check failed: %s", exc)

    def _show_self_update_dialog(self, version, release_notes_markdown):
        if getattr(self, "_quitting", False):
            return
        try:
            from sff.gui.dialogs.self_update_dialog import SelfUpdateDialog
            dlg = SelfUpdateDialog(self, version, release_notes_markdown)
            self._self_update_dlg = dlg  # keep a reference so it isn't GC'd
            dlg.download_now.connect(
                lambda: self._run_tool(lambda: self.ui.check_updates(self.ui.os_type))
            )
            dlg.skip_this_version.connect(
                lambda: self._persist_skipped_version(version)
            )
            dlg.show()
        except Exception as exc:
            logger.warning("self-update dialog failed to show: %s", exc)

    def _persist_skipped_version(self, version):
        try:
            from sff.core.storage.settings import set_setting
            from sff.core.structs import Settings
            set_setting(Settings.LAST_SKIPPED_VERSION, version)
        except Exception as exc:
            logger.warning("could not persist skipped version: %s", exc)

    def eventFilter(self, obj, event):
        if obj is getattr(self, "_web_view", None) and event.type() == QEvent.Type.Resize:
            splash = getattr(self, "_web_splash", None)
            if splash is not None and splash.isVisible():
                splash.resize(self._web_view.size())
        return super().eventFilter(obj, event)

    # ── LumaCore status banner ───────────────────────────────────

    def _show_lumacore_banner(self, text: str):
        banner = getattr(self, "_lumacore_banner", None)
        if banner is None:
            return
        banner.setText(text)
        banner.setVisible(True)

    def _hide_lumacore_banner(self):
        banner = getattr(self, "_lumacore_banner", None)
        if banner is None:
            return
        banner.setVisible(False)

    def lumacore_banner_shown(self) -> bool:
        banner = getattr(self, "_lumacore_banner", None)
        return bool(banner is not None and banner.isVisible())

    def _simple_mode(self) -> bool:
        return getattr(self, "_ui_mode", "simple") == "simple"

    def _notify_simple(self, message: str) -> None:
        """Surface a would-be modal as a non-blocking Simple UI notice."""
        bridge = getattr(self, "_web_bridge", None)
        if bridge is None:
            return
        try:
            bridge.simple_notice.emit(str(message))
        except Exception:
            logger.debug("could not emit Simple UI notice", exc_info=True)

    def ask_restart_steam_for_patterns(self) -> None:
        """Modal prompt after a startup pattern prewarm filled the cache while
        the warning banner was up. restart_steam kills Steam, so a game
        downloading through Steam right now would be interrupted; the dialog
        text says to pause it rather than silently deferring the offer."""
        bridge = getattr(self, "_web_bridge", None)
        if self._simple_mode():
            self._notify_simple(
                "LumaCore patterns downloaded. Restart Steam to apply them. "
                "Pause any download first."
            )
            return
        from PyQt6.QtWidgets import QMessageBox

        reply = QMessageBox.question(
            self,
            "Restart Steam?",
            "NeoMidra downloaded the LumaCore patterns for the current Steam\n"
            "build. Restart Steam now to apply them?\n\n"
            "Any game downloading through Steam should be paused first.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes and bridge is not None:
            bridge.restart_steam()

    def offer_steam_update_for_unsupported_build(self) -> None:
        """No LumaCore pattern exists for the installed Steam build, so that
        build cannot be supported however long it stays. Steam auto-updates
        are the way out, so unblock them and tell the user.

        Only a blocked steam.cfg is touched: an already-unblocked setup is
        left alone, and re-enabling flips the state, so this prompts once per
        block instead of every launch.
        """
        from PyQt6.QtWidgets import QMessageBox

        from sff.quick_tools import steam_updates

        try:
            if steam_updates.get_state(self.steam_path) != "blocked":
                return
            steam_updates.unblock_updates(self.steam_path)
        except Exception:
            logger.warning("Could not re-enable Steam updates", exc_info=True)
            return

        bridge = getattr(self, "_web_bridge", None)
        if self._simple_mode():
            self._notify_simple(
                "LumaCore has no pattern for this Steam build. Steam updates "
                "were re-enabled — restart Steam to update."
            )
            return
        reply = QMessageBox.question(
            self,
            "Steam update required",
            "LumaCore has no pattern for this Steam build — the client is older\n"
            "than the builds it supports.\n\n"
            "Steam auto-updates were re-enabled so the client can update.\n"
            "Restart Steam now to update? Pause any running download first.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.Yes,
        )
        if reply == QMessageBox.StandardButton.Yes and bridge is not None:
            bridge.restart_steam()

    # ── Worker management ────────────────────────────────────────

    def _start_worker(self, func, label: str = "action", on_done=None):
        # Detect a stale worker thread that is "not running" but the
        # references weren't reset yet (subprocess that opened a separate
        # cmd window and returned can leave us in this state). Treat
        # that as completed and proceed.
        if self._worker_thread is not None:
            try:
                still_running = self._worker_thread.isRunning()
            except Exception:
                still_running = False
            if not still_running:
                self._worker_thread = None
                self._worker = None
        if self._worker_thread is not None and self._worker_thread.isRunning():
            QMessageBox.information(self, "Busy", "An action is already running.")
            return
        self._append_log(f"\n--- Running: {label} ---\n")
        old_stdout = sys.stdout
        old_stderr = sys.stderr
        sys.stdout = self._stream_emitter  # type: ignore[assignment]
        sys.stderr = self._stream_emitter  # type: ignore[assignment]
        worker_error = {"message": ""}
        self._worker = GenericWorker(func)
        self._worker_thread = QThread()
        self._worker.moveToThread(self._worker_thread)
        def _on_finish(_result):
            sys.stdout = old_stdout
            sys.stderr = old_stderr
            wt = self._worker_thread
            if wt is not None:
                try:
                    wt.quit()
                    # Cap the wait so a stuck thread doesn't freeze the
                    # whole window. The worker subprocess (Steamless,
                    # cmd window) has already returned by this point;
                    # we just need the QThread event loop to drain.
                    wt.wait(2000)
                except Exception:
                    pass
                try:
                    wt.deleteLater()
                except Exception:
                    pass
            self._worker_thread = None
            self._worker = None
            self._append_log(f"--- Done: {label} ---\n")
            if on_done:
                self._last_worker_error = worker_error.get("message", "")
                on_done()
        def _on_error(msg):
            worker_error["message"] = str(msg or "")
            self._append_log(f"Error: {msg}\n")
        self._worker.finished.connect(_on_finish)
        self._worker.error.connect(_on_error)
        self._worker_thread.started.connect(self._worker.run)
        self._worker_thread.start()

    def _run_steamless_for_acf(self, acf):
        """Web UI entry point for Remove DRM (Steamless).

        Pops a single QFileDialog rooted at the game folder, runs Steamless
        on the picked exe, and surfaces the (success, message) tuple as a
        task_finished signal so the JS handler can show the result.

        Mirrors the classic UI Library-tab flow exactly so behaviour matches
        regardless of which UI the user clicked from.
        """
        import json
        from sff.gui.gui_prompts import _on_gui_thread

        def _pick_exe():
            start_dir = str(acf.path) if acf and acf.path else ""
            exe_path_str, _ = QFileDialog.getOpenFileName(
                self,
                "Select game executable",
                start_dir,
                "Executables (*.exe)",
            )
            return exe_path_str

        # Marshal to GUI thread because web_bridge calls us from a worker thread.
        exe_path_str = _on_gui_thread(_pick_exe)
        if not exe_path_str:
            # User cancelled — emit task_finished with a polite message.
            if hasattr(self, "_web_bridge") and self._web_bridge is not None:
                self._web_bridge.task_finished.emit(json.dumps({
                    "task": "steamstub",
                    "success": False,
                    "message": "Cancelled — no executable selected.",
                }))
            return

        exe_path = Path(exe_path_str)

        result_box: dict = {}
        def _runner():
            result_box["result"] = self.ui.run_steamless_direct(acf, exe_path)

        def _show_result():
            tup = result_box.get("result")
            ok, msg = (False, "Steamless: no result returned")
            if isinstance(tup, tuple) and len(tup) == 2:
                ok, msg = bool(tup[0]), str(tup[1])
            if hasattr(self, "_web_bridge") and self._web_bridge is not None:
                self._web_bridge.task_finished.emit(json.dumps({
                    "task": "steamstub",
                    "success": ok,
                    "message": msg,
                }))

        self._start_worker(_runner, "Remove SteamStub (Steamless)", on_done=_show_result)

    def _ask_steamauto_mode(self) -> str | None:
        """Ask the user whether to run SteamAutoCrack in full mode
        (Goldberg + Steamless, breaks Steam achievements) or Steamless-only
        mode (just unpack SteamStub, achievement-safe).

        Returns 'full', 'steamless_only', or None if the user cancels.

        Honours the STEAMAUTO_DEFAULT_MODE setting: if set to "full" or
        "steamless_only", returns that directly without prompting. Empty
        string / unset means ask every time (the historical behaviour).
        """
        try:
            from sff.core.storage.settings import get_setting
            from sff.core.structs import Settings
            saved = (get_setting(Settings.STEAMAUTO_DEFAULT_MODE) or "").strip()
            if saved in ("full", "steamless_only"):
                return saved
        except Exception:
            # Settings module not loaded yet, or the value is corrupt.
            # Fall through to the picker so the user is never blocked.
            pass

        box = QMessageBox(self)
        box.setIcon(QMessageBox.Icon.Question)
        box.setWindowTitle("SteamAutoCrack Mode")
        box.setText("How would you like to run SteamAutoCrack?")
        box.setInformativeText(
            "Apply Both: install Goldberg emulator AND remove SteamStub. "
            "Breaks Steam achievements (Goldberg replaces the Steam API).\n\n"
            "Steamless only: just remove the SteamStub DRM wrapper. "
            "Achievement-safe — keeps the Steam API intact."
        )
        full_btn = box.addButton("Apply Both (Goldberg + Steamless)", QMessageBox.ButtonRole.AcceptRole)
        sl_btn = box.addButton("Steamless Only (achievement-safe)", QMessageBox.ButtonRole.ActionRole)
        cancel_btn = box.addButton(QMessageBox.StandardButton.Cancel)
        box.exec()
        clicked = box.clickedButton()
        if clicked is full_btn:
            return "full"
        if clicked is sl_btn:
            return "steamless_only"
        return None

    def _run_steam_auto_with_acf(self, acf, mode: str | None = None):
        """Web UI entry point — ACF already resolved, runs on main thread via _start_worker.

        mode arg lets the Web UI pre-pick the mode after its own dialog.
        When None (legacy callers), this falls back to the Qt mode picker.
        """
        import json
        from sff.game.steamauto import run_steamauto
        if mode is None:
            mode = self._ask_steamauto_mode()
            if mode is None:
                return
        game_path = acf.path
        app_id = acf.app_id or "0"
        result_box: dict = {"code": None}
        def _job():
            result_box["code"] = run_steamauto(game_path, app_id, mode=mode, print_func=print)
        def _done():
            if hasattr(self, '_web_bridge') and self._web_bridge:
                worker_error = getattr(self, "_last_worker_error", "")
                code = result_box.get("code")
                success = (not worker_error) and code == 0
                if worker_error:
                    message = f"SteamAutoCrack ({mode}) failed: {worker_error}"
                elif code == 0:
                    message = f"SteamAutoCrack ({mode}) completed"
                else:
                    message = f"SteamAutoCrack ({mode}) failed with exit code {code}"
                self._web_bridge.task_finished.emit(json.dumps({
                    "task": "steam_auto", "success": success,
                    "message": message,
                }))
        self._start_worker(_job, label=f"SteamAutoCrack ({mode})", on_done=_done)

    def _run_tool(self, func):
        label = getattr(func, "__name__", "tool")
        self._start_worker(func, label)

    # ── Log ──────────────────────────────────────────────────────

    def _append_log(self, text):
        text = _ANSI_RE.sub("", text)
        if not hasattr(self, 'log_text') or self.log_text is None:
            return
        self.log_text.moveCursor(QTextCursor.MoveOperation.End)
        self.log_text.insertPlainText(text)
        self.log_text.moveCursor(QTextCursor.MoveOperation.End)

    # ── Theme ────────────────────────────────────────────────────

    def _set_theme(self, key, save=True):
        self._current_theme = key
        _, style = THEMES[key]
        self.setStyleSheet(style)
        if hasattr(self, 'game_combo') and self.game_combo is not None:
            self.game_combo._update_arrow()
        if save:
            from sff.core.storage.settings import set_setting
            from sff.core.structs import Settings as _S
            set_setting(_S.THEME, key)

    def changeEvent(self, event):
        super().changeEvent(event)

    # ── Log forwarding to web UI ────────────────────────────────

    def _forward_log_to_web(self, levelno: int, html: str):
        """Forward log records to the web bridge so the web UI log panel shows them.

        Buffered. The actual emit happens in `_flush_web_log_buffer`
        on a 100ms timer so a producer firing thousands of records
        per second cannot overwhelm QtWebEngine's renderer process.
        """
        if not getattr(self, '_web_ui_active', True):
            return
        if not (hasattr(self, '_web_bridge') and self._web_bridge):
            return
        import logging
        if levelno <= logging.DEBUG:
            lvl = 'DEBU'
        elif levelno <= logging.INFO:
            lvl = 'INFO'
        elif levelno <= logging.WARNING:
            lvl = 'WARN'
        else:
            lvl = 'ERRO'
        # Strip HTML tags for the web UI (it applies its own formatting)
        import re
        text = re.sub(r'<[^>]+>', '', html).strip()
        # Remove the leading HH:MM:SS timestamp already embedded by QtLogHandler
        # to avoid double-timestamps when the JS log panel adds its own.
        text = re.sub(r'^\d{2}:\d{2}:\d{2}\s*', '', text)
        # QtLogHandler embeds level name — strip to avoid double prefix
        text = re.sub(r'^\[[A-Z]{4}\]\s*', '', text)
        if not text:
            return
        # Hard-drop list for known-spammy debug patterns. These fire per
        # filtered row during Store search and during preserver tick;
        # they're useful in debug.log on disk but in the live log panel
        # they pile up to hundreds of lines per query and the modern UI
        # gets bogged down. File log keeps them for triage. Live log
        # never sees them. The "not responding" reports during searching
        # were caused by this exact spam.
        if lvl == 'DEBU':
            _SPAM_NEEDLES = (
                'search_games: filtered Hubcap',
                'restore_manifest: no staged copy',
                'Cache hit for key:',
                'Cache expired for key:',
                'Loaded app ',
                'Cached data for key:',
                'Saved cache with',
                'Logging in anonymously',
                'Anonymous login done',
                'Getting app info...',
                'Getting info for ',
                'Product info request took:',
                'Reading app info from cache',
                'Cache hit for key:',
                'Cache expired for key:',
                'Cache miss for key:',
            )
            for needle in _SPAM_NEEDLES:
                if needle in text:
                    return
        # Drop DEBUG lines first when the buffer is hot — debug noise
        # during parallel manifest downloads is the main offender and
        # the user can re-enable verbose logging from the log panel
        # itself if they need it.
        if lvl == 'DEBU' and len(self._web_log_buffer) > self._web_log_buffer_max // 2:
            self._web_log_dropped += 1
            return
        if len(self._web_log_buffer) >= self._web_log_buffer_max:
            self._web_log_dropped += 1
            return
        self._web_log_buffer.append(f'[{lvl}] {text}')

    def _forward_stdout_to_web(self, text: str):
        """Forward _stream_emitter stdout lines to the web UI log panel.

        Buffered. Same flush path as `_forward_log_to_web`.
        """
        if not getattr(self, '_web_ui_active', True):
            return
        if not (hasattr(self, '_web_bridge') and self._web_bridge):
            return
        text = _ANSI_RE.sub("", text).strip()
        if not text:
            return
        if len(self._web_log_buffer) >= self._web_log_buffer_max:
            self._web_log_dropped += 1
            return
        self._web_log_buffer.append(f'[INFO] {text}')

    def _buffer_qt_log(self, text: str):
        """Buffer a print() line for the Qt-side log surfaces.

        The legacy menubar QTextEdit and the dockable GlobalLogWindow
        used to be wired straight to the StreamEmitter signal, which
        meant every print() ran insertHtml + moveCursor on the GUI
        thread synchronously. The Steam-option download path prints
        hundreds of lines per depot and that turned the whole window
        unresponsive for the length of the download (c's 10-minute
        freeze). Buffer here, drain on the 100ms timer.
        """
        text = _ANSI_RE.sub("", text).strip()
        if not text:
            return
        if len(self._qt_log_buffer) >= self._qt_log_buffer_max:
            self._qt_log_dropped += 1
            return
        self._qt_log_buffer.append(text)

    def _flush_qt_log_buffer(self):
        """Drain buffered print() lines onto the Qt-side log surfaces.

        Two consumers: the dockable GlobalLogWindow and the legacy
        menubar QTextEdit. We join the buffered lines and run ONE
        insertHtml / insertPlainText per surface per tick, so a 200-
        line burst becomes 1 GUI-thread reflow instead of 200.
        """
        if not self._qt_log_buffer and not self._qt_log_dropped:
            return
        if self._qt_log_dropped > 0 and self._qt_log_buffer:
            dropped = self._qt_log_dropped
            self._qt_log_dropped = 0
            try:
                self._qt_log_buffer.append(
                    f'(Qt log batch dropped {dropped} line(s); throttled)'
                )
            except Exception:
                pass
        try:
            payload = '\n'.join(self._qt_log_buffer)
        except Exception:
            payload = ''
        self._qt_log_buffer.clear()
        if not payload:
            return
        log_window = getattr(self, '_log_window', None)
        if log_window is not None:
            try:
                log_window.append_text(payload)
            except Exception:
                pass
        log_text = getattr(self, 'log_text', None)
        if log_text is not None:
            try:
                self._append_log(payload + "\n")
            except Exception:
                pass

    def _flush_web_log_buffer(self):
        """Drain the buffered log lines onto the QtWebChannel.

        At most one emit per timer tick (100ms) and the payload is
        joined with newlines so the JS side does one DOM batch
        insert per tick, not per line.
        """
        if not getattr(self, '_web_ui_active', True):
            self._web_log_buffer.clear()
            return
        if not (hasattr(self, '_web_bridge') and self._web_bridge):
            return
        if not self._web_log_buffer and not self._web_log_dropped:
            return
        if self._web_log_dropped > 0 and self._web_log_buffer:
            # Surface dropped-lines count once per flush so the user
            # knows logging was throttled. Do not amplify under load:
            # the dropped marker counts towards the buffer cap on
            # the next tick.
            dropped = self._web_log_dropped
            self._web_log_dropped = 0
            try:
                self._web_log_buffer.append(
                    f'[WARN] (web log batch dropped {dropped} line(s) — verbose logging is throttled)'
                )
            except Exception:
                pass
        try:
            payload = '\n'.join(self._web_log_buffer)
        except Exception:
            payload = ''
        self._web_log_buffer.clear()
        if payload:
            try:
                self._web_bridge.log_message.emit(payload)
            except Exception:
                # Web bridge tore down between buffer fill and flush;
                # next tick will be a no-op.
                pass

    # ── Music mute ───────────────────────────────────────────────

    def _toggle_mute(self):
        if self.ui.midi_player is None:
            return
        self._music_muted = not self._music_muted
        self.ui.midi_player.set_muted(self._music_muted)
        self._mute_btn.setText("Unmute" if self._music_muted else "Mute")

    # ── Settings dialog ──────────────────────────────────────────

    def _apply_setting_live(self, s, parent_widget=None):
        from sff.core.structs import Settings
        if s == Settings.PLAY_MUSIC:
            from sff.core.storage.settings import get_setting
            val = get_setting(Settings.PLAY_MUSIC)
            if val:
                self.ui.kill_midi_player()
                self.ui.init_midi_player()
            else:
                self.ui.kill_midi_player()
        elif s == Settings.STEAM_PATH:
            if parent_widget:
                QMessageBox.information(
                    parent_widget,
                    "Restart Recommended",
                    "Steam path changed. Please restart NeoMidra for all changes to take full effect.",
                )
        elif s == Settings.LANGUAGE:
            from sff.i18n import set_language
            from sff.core.storage.settings import get_setting
            set_language(get_setting(Settings.LANGUAGE))
        elif s == Settings.SAVE_WATCHER_INTERVAL:
            self._start_save_watcher()
        elif s == Settings.SHOW_UPDATE_PROMPTS:
            # Apply the toggle to disk on the spot. LumaCore's hot-reload
            # watcher picks the .lua up without a Steam restart so the
            # next time the user looks at their library the prompt state
            # matches the toggle.
            try:
                from sff.game.update_prompt_override import apply_setting
                from sff.core.storage.settings import get_setting
                from sff.steam_path import validate_steam_path
                raw = get_setting(Settings.STEAM_PATH)
                steam_path = Path(raw) if raw else None
                if steam_path is not None and validate_steam_path(steam_path):
                    apply_setting(steam_path, bool(get_setting(Settings.SHOW_UPDATE_PROMPTS)))
            except Exception:
                logger.exception("SHOW_UPDATE_PROMPTS apply_setting raised")

    def resizeEvent(self, event):
        super().resizeEvent(event)

    def showEvent(self, event):
        super().showEvent(event)
        self._restore_webview_gpu()
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = int(self.winId())
                GWL_STYLE = -16
                WS_THICKFRAME = 0x00040000
                style = ctypes.windll.user32.GetWindowLongW(hwnd, GWL_STYLE)
                ctypes.windll.user32.SetWindowLongW(hwnd, GWL_STYLE, style | WS_THICKFRAME)
                SWP_FRAMECHANGED = 0x0020
                SWP_NOMOVE = 0x0002
                SWP_NOSIZE = 0x0001
                SWP_NOZORDER = 0x0004
                ctypes.windll.user32.SetWindowPos(
                    hwnd, 0, 0, 0, 0, 0,
                    SWP_FRAMECHANGED | SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER,
                )
            except Exception:
                pass

    def _release_webview_gpu(self):
        if not self._web_ui_active or not hasattr(self, '_web_view'):
            return
        try:
            self._web_view.setVisible(False)
        except Exception:
            pass

    def _restore_webview_gpu(self):
        if not self._web_ui_active or not hasattr(self, '_web_view'):
            return
        self._web_view.setVisible(True)

    # ── Tray / close-to-tray ────────────────────────────────────

    def set_tray(self, tray):
        self._tray = tray

    def force_quit(self):
        self._save_watcher_timer.stop()
        if hasattr(self, "_update_check_timer"):
            self._update_check_timer.stop()
        if hasattr(self, "_web_log_flush_timer") and self._web_log_flush_timer.isActive():
            self._web_log_flush_timer.stop()
        if hasattr(self, "_qt_log_flush_timer") and self._qt_log_flush_timer.isActive():
            self._qt_log_flush_timer.stop()
        if self._tray is not None:
            self._tray.minimize_to_tray = False
        self.close()

    def closeEvent(self, event):
        from sff.core.storage.settings import set_setting
        from sff.core.structs import Settings as _S
        try:
            set_setting(_S.WINDOW_GEOMETRY, self.saveGeometry().toHex().data().decode())
        except Exception:
            pass
        # Read live so Settings toggles take effect without restart.
        # Default ON: X button hides to tray. The user can flip the
        # CLOSE_TO_TRAY checkbox in Settings to make X quit instead.
        # Treat missing / empty / explicit-True values as ON; only
        # "False" / "false" / "0" disable tray behaviour.
        from sff.core.storage.settings import get_setting
        try:
            raw = get_setting(_S.CLOSE_TO_TRAY)
        except Exception:
            raw = None
        close_to_tray = self._setting_default_on(raw)
        if (
            self._tray is not None
            and self._tray.minimize_to_tray
            and close_to_tray
        ):
            event.ignore()
            self.hide()
            self._release_webview_gpu()
            if not self._tray_hide_notified:
                self._tray_hide_notified = True
                self._tray.notify(
                    "NeoMidra",
                    "NeoMidra is running in the system tray. Click the ^ arrow near the clock to find it.",
                )
        else:
            # OFF branch: the tray icon is parented to QApplication, so leaving
            # it alive after event.accept() keeps the process running. Hide it
            # and drop the reference so QApplication has nothing to hold onto,
            # then quit + accept so the close finishes within ~1 s.
            if not getattr(self, "_quitting", False):
                self._quitting = True
                self._save_watcher_timer.stop()
                if hasattr(self, "_update_check_timer"):
                    self._update_check_timer.stop()
                tray = self._tray
                if tray is not None:
                    self._tray = None
                    try:
                        tray.minimize_to_tray = False
                    except Exception:
                        pass
                    try:
                        tray.hide()
                    except Exception:
                        pass
                QApplication.instance().quit()
            event.accept()

    # ── Background save watcher ──────────────────────────────────

    def _start_save_watcher(self):
        from sff.core.storage.settings import get_setting
        from sff.core.structs import Settings as _S
        try:
            interval_min = int(get_setting(_S.SAVE_WATCHER_INTERVAL) or 10)
        except (ValueError, TypeError):
            interval_min = 10
        self._save_watcher_timer.stop()
        if interval_min > 0:
            self._save_watcher_timer.start(interval_min * 60 * 1000)

    def _run_background_save_watcher(self):
        import threading
        t = threading.Thread(target=self._do_background_save_backup, daemon=True)
        t.start()

    def _do_background_save_backup(self):
        import json
        from sff.core.storage.settings import get_setting
        from sff.core.structs import Settings as _S
        steam32_id = get_setting(_S.STEAM32_ID)
        steam_path = getattr(self, 'steam_path', None)
        provider_config_raw = get_setting(_S.LAST_BACKUP_PROVIDER_CONFIG)
        if not steam32_id or not steam_path:
            return
        try:
            if provider_config_raw:
                cfg = json.loads(provider_config_raw)
                self._cloud_save_backup(cfg, steam_path, steam32_id)
            else:
                self._local_save_backup(steam_path, steam32_id)
        except Exception:
            logger.debug('Save watcher error', exc_info=True)

    def _local_save_backup(self, steam_path, steam32_id):
        from sff.cloud.cloud_saves import CloudSaves
        userdata_dir = Path(steam_path) / 'userdata' / str(steam32_id)
        if not userdata_dir.exists():
            return
        cs = CloudSaves()
        backed_up = 0
        for app_dir in userdata_dir.iterdir():
            if not app_dir.is_dir():
                continue
            remote_dir = app_dir / 'remote'
            if not remote_dir.exists():
                continue
            all_files = [f for f in remote_dir.rglob('*') if f.is_file()]
            if not all_files:
                continue
            last_mtime = max(f.stat().st_mtime for f in all_files)
            existing = cs.get_backups(app_dir.name)
            if existing:
                newest_ts = max(b.timestamp for b in existing)
                if last_mtime <= newest_ts:
                    continue
            cs.backup(app_dir.name, str(remote_dir))
            backed_up += 1
        if backed_up:
            logger.debug('Save watcher (local): backed up %d game(s)', backed_up)

    def _cloud_save_backup(self, cfg, steam_path, steam32_id):
        from sff.cloud.cloud_saves import (
            scan_all_save_locations,
            backup_save_location_local,
            backup_save_location_rclone,
            backup_save_location_gdrive,
        )
        entries = scan_all_save_locations(steam_path=steam_path, steam32_id=steam32_id)
        if not entries:
            return
        provider = cfg.get('provider', 'local').lower()
        backed_up = 0
        if provider == 'local':
            dest_path = cfg.get('dest_path', '')
            if not dest_path:
                return
            for entry in entries:
                if backup_save_location_local(entry, dest_path):
                    backed_up += 1
        elif provider == 'rclone':
            import subprocess
            from concurrent.futures import ThreadPoolExecutor, as_completed
            import sys as _sys
            rclone_exe = cfg.get('rclone_exe', '')
            remote_dest = cfg.get('remote_dest', '')
            if not rclone_exe:
                from sff.cloud.rclone_binary import ensure_rclone_exe
                resolved = ensure_rclone_exe()
                if resolved:
                    rclone_exe = str(resolved)
            if not rclone_exe or not remote_dest:
                return
            with ThreadPoolExecutor(max_workers=10) as ex:
                futures = {ex.submit(backup_save_location_rclone, e, rclone_exe, remote_dest): e for e in entries}
                for fut in as_completed(futures):
                    try:
                        if fut.result():
                            backed_up += 1
                    except Exception:
                        pass
        elif provider == 'gdrive_api':
            from sff.cloud.google_drive import get_service, get_backup_root, is_authenticated
            from concurrent.futures import ThreadPoolExecutor, as_completed
            if not is_authenticated():
                return
            svc = get_service()
            if not svc:
                return
            root_id = get_backup_root(svc)
            if not root_id:
                return
            folder_cache = {}
            with ThreadPoolExecutor(max_workers=10) as ex:
                futures = {ex.submit(backup_save_location_gdrive, e, get_service(), root_id,
                                     None, dict(folder_cache)): e for e in entries}
                for fut in as_completed(futures):
                    try:
                        if fut.result():
                            backed_up += 1
                    except Exception:
                        pass
        if backed_up:
            logger.debug('Save watcher (%s): backed up %d entries', provider, backed_up)

    # ── About ────────────────────────────────────────────────────

    def _check_lumacore_update_on_startup(self):
        if sys.platform != "win32" or getattr(self, "_quitting", False):
            return
        self._web_bridge.lumacore_check_update("")

    def _on_lumacore_version_checked(self, payload):
        import json

        try:
            result = json.loads(payload)
        except (TypeError, ValueError) as exc:
            logger.warning("Invalid LumaCore version check result: %s", exc)
            return
        if isinstance(result, dict):
            self._show_lumacore_update_warning(result)
        else:
            logger.warning("Unexpected LumaCore version check result: %r", result)

    def _show_lumacore_update_warning(self, result, force=False):
        if sys.platform != "win32" or getattr(self, "_quitting", False):
            return
        installed = result.get("installed")
        latest = result.get("latest")
        if not result.get("update_available") or not installed or not latest:
            return
        pair = (installed, latest)
        if not force and pair == self._warned_lumacore_pair:
            logger.debug("LumaCore warning already shown for %s -> %s", installed, latest)
            return
        self._warned_lumacore_pair = pair
        logger.warning("LumaCore is outdated: installed=%s latest=%s", installed, latest)

        if self._simple_mode():
            self._notify_simple(
                "LumaCore is outdated (installed {installed}, latest {latest}). "
                "Use Auto LC Setup to install the latest version.".format(
                    installed=installed, latest=latest
                )
            )
            return

        if self._lumacore_update_dlg is None:
            dlg = QMessageBox(self)
            dlg.setWindowTitle(T("LumaCore is outdated"))
            dlg.setIcon(QMessageBox.Icon.Warning)
            dlg.setTextFormat(Qt.TextFormat.PlainText)
            dlg.setText(T(
                "Steam modifications might not work properly when your LumaCore version is outdated."
            ))
            dlg.setStandardButtons(QMessageBox.StandardButton.Ok)
            dlg.setDefaultButton(QMessageBox.StandardButton.Ok)
            self._lumacore_update_dlg = dlg

        if self._web_ui_active:
            guidance = T("Use Auto LC Setup to install the latest LumaCore version.")
        else:
            guidance = T("Use Install / Update LumaCore to install the latest version.")
        self._lumacore_update_dlg.setInformativeText(
            T("Installed: {installed}\nLatest: {latest}").format(installed=installed, latest=latest)
            + "\n\n" + guidance
        )
        self._lumacore_update_dlg.open()

