"""Wires the orb, the wheel, the quick panel, the clipboard watcher, the hotkey and the tray icon together."""
import json
import sys
import time
from pathlib import Path

from PySide6.QtCore import QMimeData, QPointF, Qt, QUrl
from PySide6.QtGui import QAction, QDesktopServices, QGuiApplication, QIcon, QImage, QPainter, QPixmap
from PySide6.QtNetwork import QLocalServer, QLocalSocket
from PySide6.QtWidgets import QApplication, QMenu, QSystemTrayIcon

from . import winpaste
from .capture import ClipboardWatcher
from .gfx import CardCache, draw_orb
from .hotkey import GlobalHotKey
from .orb import ORB_GLYPH, OrbWidget
from .quick import MAX_ITEMS, QuickPanel
from .store import ClipStore
from .wheel import WheelWindow

APP_KEY = "ClipOrb-single-instance"
DEFAULTS = {"hotkey": "Ctrl+1", "quick_count": 5, "max_copy_mb": 200, "history_limit": 50,
            "orb_dwell_ms": 2000}
MENU_STYLE = """
QMenu { background: #14162b; color: #e8ebff; border: 1px solid #2c3060; padding: 6px; }
QMenu::item { padding: 7px 22px; border-radius: 6px; }
QMenu::item:selected { background: #2f3680; }
QMenu::separator { height: 1px; background: #2c3060; margin: 5px 8px; }
QMenu::indicator { width: 12px; height: 12px; }
"""


def base_dir():
    """The project folder: next to ClipOrb.exe when frozen, else the project root. Everything is resolved from
    here, so the whole folder can be moved anywhere."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def load_settings(root):
    """Read settings.json, writing the defaults on first run. Returns (settings, warning or None)."""
    path = root / "settings.json"
    settings = dict(DEFAULTS)
    if not path.exists():
        try:
            path.write_text(json.dumps(DEFAULTS, indent=2) + "\n", encoding="utf-8")
        except OSError:
            pass
        return settings, None
    try:
        settings.update(json.loads(path.read_text(encoding="utf-8")))
        return settings, None
    except (OSError, ValueError) as err:
        return dict(DEFAULTS), f"settings.json could not be read ({err}); using the defaults."


def orb_icon():
    pm = QPixmap(64, 64)
    pm.fill(Qt.transparent)
    p = QPainter(pm)
    p.setRenderHint(QPainter.Antialiasing)
    draw_orb(p, QPointF(32, 32), 15, 1.0, {}, 0, glyph=ORB_GLYPH)
    p.end()
    return QIcon(pm)


class Controller:
    def __init__(self, app, settings, warning):
        self.app = app
        self.settings = settings
        root = base_dir()
        self.store = ClipStore(root, limit=max(1, int(settings["history_limit"])))
        self.cards = CardCache(self.store)
        self.quick_count = max(1, min(MAX_ITEMS, int(settings["quick_count"])))
        self.target = 0                         # the window that had focus before ClipOrb showed itself
        self._closed_at = 0.0

        self.watcher = ClipboardWatcher(self.store, app.clipboard(), int(float(settings["max_copy_mb"]) * 1024 * 1024))
        self.watcher.recorded.connect(self._on_recorded)

        self.wheel = WheelWindow(self.store, self.cards)
        self.wheel.closed.connect(self._on_wheel_closed)
        self.wheel.picked.connect(self.paste)
        self.wheel.context_requested.connect(self.show_menu)

        self.quick = QuickPanel(self.cards)
        self.quick.picked.connect(self.paste)

        self.orb = OrbWidget(save_path=root / "orb.json", dwell_ms=int(settings["orb_dwell_ms"]))
        self.orb.set_clips(self.store.clips)
        self.orb.activated.connect(self.open_wheel)
        self.orb.context_requested.connect(self.show_menu)

        self.menu = self._build_menu()
        self.tray = QSystemTrayIcon(orb_icon(), app)
        self.tray.setToolTip("ClipOrb")
        self.tray.setContextMenu(self.menu)
        self.tray.activated.connect(
            lambda reason: reason == QSystemTrayIcon.Trigger and self.open_wheel(force=True))
        self.tray.show()

        self.hotkey = self._start_hotkey(settings["hotkey"])
        app.aboutToQuit.connect(self.hotkey.close)

        screen = QGuiApplication.primaryScreen()
        self.orb.place(screen)
        screen.availableGeometryChanged.connect(lambda *_: self.orb.place(screen))
        self.orb.show_orb()
        if warning:
            self.notify(warning)

    # ── setup ───────────────────────────────────────────────────────────────
    def _build_menu(self):
        menu = QMenu()
        menu.setStyleSheet(MENU_STYLE)
        entries = [
            (f"Open the wheel  ({self.settings['hotkey']})", lambda: self.open_wheel(force=True)),
            ("Quick paste  (latest copies)", self.open_quick),
            (None, None),
            ("Pause capturing", None),
            (None, None),
            ("Open clips folder", self.open_folder),
            ("Open archive folder", self.open_archive),
            (None, None),
            ("Quit ClipOrb", self.app.quit),
        ]
        for text, slot in entries:
            if text is None:
                menu.addSeparator()
            elif slot is None:                  # the one checkable entry: pause capturing
                action = QAction(text, menu)
                action.setCheckable(True)
                action.toggled.connect(self._set_paused)
                menu.addAction(action)
            else:
                action = QAction(text, menu)
                action.triggered.connect(slot)
                menu.addAction(action)
        return menu

    def _start_hotkey(self, combo):
        try:
            hotkey = GlobalHotKey(combo)
        except ValueError as err:
            self.notify(f"{err}. Using {DEFAULTS['hotkey']} instead.")
            hotkey = GlobalHotKey(DEFAULTS["hotkey"])
        if not hotkey.registered:
            self.notify(f"{hotkey.combo} is already used by another app, so the hotkey is off. "
                        f"Change \"hotkey\" in settings.json.")
        hotkey.pressed.connect(self.open_hotkey)
        return hotkey

    def notify(self, text):
        self.tray.showMessage("ClipOrb", text, QSystemTrayIcon.Information, 6000)

    # ── opening the three surfaces ──────────────────────────────────────────
    def _capture_target(self):
        hwnd = winpaste.foreground_window()
        ours = {int(w.winId()) for w in (self.wheel, self.quick, self.orb) if w.winId()}
        if hwnd and hwnd not in ours:
            self.target = hwnd

    def open_hotkey(self):
        """Ctrl+1: open the Orb's wheel on the top item (permanent clips first, then last used).
        Pressed again while the wheel is open, it moves the highlight on."""
        if self.wheel.isVisible() and self.wheel.opening:
            self.wheel.step(1)
            return
        self.quick.close_panel()
        if not self.wheel.isVisible():
            self._capture_target()
        self.orb.hide_orb()
        self.wheel.show_wheel(self.orb.center_global(), reset_focus=True)

    def open_quick(self):
        """The hotkey: show the newest clips with the newest highlighted. Pressed again, it moves the highlight."""
        if self.quick.isVisible():
            self.quick.cycle()
            return
        if self.wheel.isVisible():
            self.wheel.hide_wheel()
        self._capture_target()
        self.quick.show_items(self.store.clips[: self.quick_count])

    def open_wheel(self, force=False):
        if self.wheel.isVisible() and self.wheel.opening:
            return
        if not force and time.monotonic() - self._closed_at < 0.35:
            return
        if not self.wheel.isVisible() and not self.quick.isVisible():
            self._capture_target()
        self.quick.close_panel()
        self.orb.hide_orb()
        self.wheel.show_wheel(self.orb.center_global())

    def _on_wheel_closed(self):
        self._closed_at = time.monotonic()
        self.orb.show_orb()

    # ── pasting ─────────────────────────────────────────────────────────────
    def paste(self, clip):
        """Put the clip on the clipboard, hand focus back to the app the user was in, and send Ctrl+V."""
        self.quick.close_panel()
        self.wheel.hide_wheel()
        if not self._put_on_clipboard(clip):
            return
        self.store.mark_used(clip)              # a paste counts as a use, which moves the clip up the list
        self.watcher.ignore_next()              # our own write must not be recorded as a new copy
        if self.target and not winpaste.paste_into(self.target):
            self.notify("Copied. Windows would not switch back to that window, so press Ctrl+V to paste.")

    def _put_on_clipboard(self, clip):
        cb = self.app.clipboard()
        if clip.type in ("text", "link"):
            cb.setText(clip.content)
            return True
        paths = self.store.paths(clip)
        if not paths:
            self.notify(f"“{clip.title}” is no longer on disk.")
            return False
        if clip.type == "image":
            cb.setImage(QImage(str(paths[0])))
        else:
            mime = QMimeData()
            mime.setUrls([QUrl.fromLocalFile(str(p)) for p in paths])
            cb.setMimeData(mime)
        return True

    # ── store and menu callbacks ────────────────────────────────────────────
    def _on_recorded(self, clip):
        self.orb.set_clips(self.store.clips)
        self.tray.setToolTip(f"ClipOrb  ·  {len(self.store.clips)} copies")
        if self.wheel.isVisible():
            self.wheel.on_store_changed()

    def _set_paused(self, paused):
        self.watcher.paused = paused

    def show_menu(self, pos):
        self.menu.popup(pos)

    def open_folder(self):
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.folder)))

    def open_archive(self):
        self.store.archive_folder.mkdir(parents=True, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(str(self.store.archive_folder)))


def main():
    app = QApplication(sys.argv)
    app.setApplicationName("ClipOrb")
    app.setQuitOnLastWindowClosed(False)

    probe = QLocalSocket()
    probe.connectToServer(APP_KEY)
    if probe.waitForConnected(250):             # already running: just pop the wheel open there
        probe.write(b"show")
        probe.flush()
        probe.waitForBytesWritten(250)
        return 0

    QLocalServer.removeServer(APP_KEY)
    server = QLocalServer()
    server.listen(APP_KEY)
    settings, warning = load_settings(base_dir())
    ctrl = Controller(app, settings, warning)
    server.newConnection.connect(lambda: (server.nextPendingConnection(), ctrl.open_wheel(force=True)))
    app.setWindowIcon(orb_icon())
    return app.exec()
