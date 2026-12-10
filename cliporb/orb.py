"""The always-on-top launcher orb that lives in the top-right corner. Ported from Sticky Orb."""
import json
import time

from PySide6.QtCore import QElapsedTimer, QPoint, QPointF, Qt, QTimer, Signal
from PySide6.QtGui import QCursor, QGuiApplication, QPainter
from PySide6.QtWidgets import QApplication, QWidget

from .gfx import draw_orb

START = time.perf_counter()
# Sticky Orb shows its note count in the centre. ClipOrb shows a C so the two orbs can be told apart.
ORB_GLYPH = "C"
# The orb opens on a deliberate hold, not on a mouse that happens to pass over it. Resting on the orb for this
# long opens the wheel; moving away cancels the wait.
DWELL_MS = 2000


def anim_time():
    """Shared clock so the orb and the wheel's mini-orb pulse in sync."""
    return time.perf_counter() - START


def screen_at(point):
    """The screen whose usable area holds `point`, or None (a monitor may have been unplugged)."""
    for screen in QGuiApplication.screens():
        if screen.availableGeometry().contains(point):
            return screen
    return None


class OrbWidget(QWidget):
    activated = Signal()
    context_requested = Signal(QPoint)

    SIZE = 104
    R = 19
    DWELL_R = R * 2                         # the pointer has to be this close to the centre: the ball, not the
                                            # empty corners of the window around it, counts as "on the orb"

    def __init__(self, save_path=None, dwell_ms=DWELL_MS):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFixedSize(self.SIZE, self.SIZE)
        self.setCursor(Qt.PointingHandCursor)
        self.setToolTip("")
        self.hover = 0.0
        self.hold = 0.0                     # 0 to 1: how far the pointer has got towards opening the wheel
        self.inside = False
        self.armed = True
        self.dwell_ms = max(0, int(dwell_ms))        # 0 means no wait: the wheel opens on the first touch
        self.type_counts = {}
        self.total = 0
        self.save_path = save_path          # JSON file that remembers where the user dragged the orb
        self.saved_pos = self._load_pos()
        self.drag = None                    # (press point, orb position) while a right-button press is held
        self.dragged = False

        self.clock = QElapsedTimer()
        self.timer = QTimer(self)
        self.timer.setTimerType(Qt.PreciseTimer)
        self.timer.timeout.connect(self._tick)

        self.hover_timer = QTimer(self)
        self.hover_timer.setSingleShot(True)
        self.hover_timer.setInterval(self.dwell_ms)      # one full hold on the orb before the wheel opens
        self.hover_timer.timeout.connect(self._fire)

        # Other apps occasionally claim topmost; politely reclaim it.
        self.raise_timer = QTimer(self)
        self.raise_timer.timeout.connect(lambda: self.isVisible() and self.raise_())
        self.raise_timer.start(2500)

    def center_global(self):
        return self.mapToGlobal(QPoint(self.SIZE // 2, self.SIZE // 2))

    def pointer_near(self):
        """True when the pointer rests on the ball itself, rather than on the empty window around it."""
        centre, now = self.center_global(), QCursor.pos()
        dx, dy = now.x() - centre.x(), now.y() - centre.y()
        return dx * dx + dy * dy <= self.DWELL_R * self.DWELL_R

    def dwell_progress(self):
        """How far the current hold has got towards opening the wheel: 0 when idle, 1 at the moment it opens."""
        left = self.hover_timer.remainingTime()
        if left < 0 or self.dwell_ms <= 0:  # no hold in progress, or a hold that is over the moment it starts
            return 0.0
        return min(1.0, max(0.0, 1.0 - left / self.dwell_ms))

    def place(self, screen):
        """Put the orb back where the user dragged it, or in the top-right corner of `screen`."""
        avail = screen.availableGeometry()
        spot = QPoint(avail.right() - self.SIZE + 1, avail.top())
        if self.saved_pos is not None:
            home = screen_at(self.saved_pos + QPoint(self.SIZE // 2, self.SIZE // 2))
            if home is not None:            # the monitor it was dragged onto is still connected
                avail, spot = home.availableGeometry(), self.saved_pos
        self.move(self._clamped(spot, avail))

    def _clamped(self, pos, avail):
        x = min(max(pos.x(), avail.left()), avail.right() - self.SIZE + 1)
        y = min(max(pos.y(), avail.top()), avail.bottom() - self.SIZE + 1)
        return QPoint(x, y)

    def _load_pos(self):
        if self.save_path is None:
            return None
        try:
            data = json.loads(self.save_path.read_text(encoding="utf-8"))
            return QPoint(int(data["x"]), int(data["y"]))
        except (OSError, ValueError, KeyError, TypeError):
            return None                     # missing or unreadable: use the default corner

    def _save_pos(self):
        if self.save_path is None:
            return
        try:
            self.save_path.write_text(json.dumps({"x": self.x(), "y": self.y()}), encoding="utf-8")
        except OSError:
            pass                            # a remembered position is not worth an error dialog

    def set_clips(self, clips):
        counts = {}
        for c in clips:
            counts[c.type] = counts.get(c.type, 0) + 1
        self.type_counts, self.total = counts, len(clips)
        self.update()

    def show_orb(self):
        # Don't re-trigger instantly if the pointer is still parked on the orb: it has to leave and come back.
        self.inside = self.pointer_near()
        self.armed = not self.inside
        self.hover, self.hold = 0.0, 0.0
        self.hover_timer.stop()
        self.show()
        self.raise_()
        self.clock.restart()
        self.timer.start(16)

    def hide_orb(self):
        self.hover_timer.stop()
        self.hold = 0.0
        self.timer.stop()
        self.hide()

    def enterEvent(self, e):
        self.inside = True
        if self.armed:
            self.hover_timer.start()        # _tick cancels it again if the pointer is not on the ball

    def leaveEvent(self, e):
        self.inside = False
        self.armed = True
        self.hover_timer.stop()

    def _fire(self):
        if self.inside and self.drag is None and self.pointer_near():
            self.activated.emit()

    def mousePressEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.activated.emit()
        elif e.button() == Qt.RightButton:
            # A right press is either a drag (moves the orb) or a click (opens the menu on release).
            self.hover_timer.stop()
            self.drag = (e.globalPosition().toPoint(), self.pos())
            self.dragged = False

    def mouseMoveEvent(self, e):
        if self.drag is None:
            return
        start, origin = self.drag
        now = e.globalPosition().toPoint()
        if not self.dragged:
            if (now - start).manhattanLength() < QApplication.startDragDistance():
                return                      # still a click, not a drag
            self.dragged = True
            self.setCursor(Qt.SizeAllCursor)
        screen = QGuiApplication.screenAt(now) or QGuiApplication.primaryScreen()
        self.move(self._clamped(origin + (now - start), screen.availableGeometry()))

    def mouseReleaseEvent(self, e):
        if e.button() != Qt.RightButton or self.drag is None:
            return
        moved = self.dragged
        self.drag = None
        self.setCursor(Qt.PointingHandCursor)
        if moved:
            self.saved_pos = self.pos()
            self._save_pos()
            # Dropped under the pointer: don't pop the wheel until the pointer leaves and comes back.
            self.inside = self.pointer_near()
            self.armed = not self.inside
        else:
            self.context_requested.emit(e.globalPosition().toPoint())

    def _tick(self):
        dt = min(0.05, self.clock.restart() / 1000.0)
        near = self.drag is None and self.pointer_near()
        if near != self.inside:             # the pointer crossed the edge of the ball
            self.inside = near
            if near:
                if self.armed:
                    self.hover_timer.start()        # a new hold starts from zero
            else:
                self.armed = True                   # walking away re-arms the orb and cancels the wait
                self.hover_timer.stop()
        target = 1.0 if self.inside else 0.0
        self.hover += (target - self.hover) * min(1.0, dt * 10)
        # The ring fills while the pointer rests on the orb, and drains away again when it leaves early.
        self.hold = max(self.dwell_progress(), self.hold - dt * 3)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing)
        c = QPointF(self.SIZE / 2, self.SIZE / 2)
        draw_orb(p, c, self.R * (1 + 0.12 * self.hover), anim_time(), self.type_counts, self.total, self.hover,
                 glyph=ORB_GLYPH, progress=self.hold)
