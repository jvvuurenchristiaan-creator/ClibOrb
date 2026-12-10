"""The quick-paste panel behind the hotkey: the newest clips side by side. The newest is highlighted."""
import time

from PySide6.QtCore import QEvent, QPoint, QPointF, QRectF, Qt, QTimer, Signal
from PySide6.QtGui import QColor, QCursor, QFont, QGuiApplication, QLinearGradient, QPainter, QPen, QRadialGradient
from PySide6.QtWidgets import QWidget

from .gfx import CARD_H, CARD_W, draw_card, relative_time
from .theme import clamp, font, type_colors, with_alpha

PANEL_W, PANEL_H = 500, 318        # the two-card size; wider panels are made for more cards
CARD_Y = 158
MAX_ITEMS = 6                       # wider than this and the row no longer fits a laptop screen


def spacing_for(n):
    """Distance between card centres: the original 196 for two cards, tighter for more."""
    return 196 if n <= 2 else 170


def panel_width(n):
    """Wide enough for n cards in one row, never narrower than the two-card panel."""
    return max(PANEL_W, 216 + spacing_for(n) * max(n - 1, 0))
GRACE = 0.35          # seconds after opening during which losing focus does not close the panel


class QuickPanel(QWidget):
    picked = Signal(object)                     # the Clip the user chose

    def __init__(self, cards):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFocusPolicy(Qt.StrongFocus)
        self.setMouseTracking(True)
        self.setFixedSize(PANEL_W, PANEL_H)
        self.cards = cards
        self.items = []
        self.index = 0
        self.amount = []                        # per-card focus amount, eased towards 0 or 1
        self.hover = None
        self.opened_at = 0.0
        self.t = 0.0
        self.clock_last = time.monotonic()
        self.timer = QTimer(self)
        self.timer.setInterval(16)
        self.timer.timeout.connect(self._tick)

    # ── showing and hiding ──────────────────────────────────────────────────
    def show_items(self, items):
        self.items = list(items)[:MAX_ITEMS]
        self.index = 0
        self.amount = [1.0 if i == 0 else 0.0 for i in range(len(self.items))]
        self.hover = None
        screen = QGuiApplication.screenAt(QCursor.pos()) or QGuiApplication.primaryScreen()
        avail = screen.availableGeometry()
        self.setFixedSize(panel_width(len(self.items)), PANEL_H)
        self.move(avail.center() - QPoint(self.width() // 2, PANEL_H // 2))
        self.opened_at = time.monotonic()
        self.show()
        self.raise_()
        self.activateWindow()
        self.setFocus()
        self.clock_last = time.monotonic()
        self.timer.start()

    def close_panel(self):
        self.timer.stop()
        self.hide()

    def cycle(self):
        """The hotkey pressed again while the panel is open: move the highlight to the next clip."""
        if self.items:
            self.step(1)

    def step(self, d):
        if self.items:
            self.index = (self.index + d) % len(self.items)
            self.update()

    def _choose(self, i):
        if 0 <= i < len(self.items):
            self.picked.emit(self.items[i])

    # ── input ───────────────────────────────────────────────────────────────
    def keyPressEvent(self, e):
        k = e.key()
        if k == Qt.Key_Escape:
            self.close_panel()
        elif k in (Qt.Key_Return, Qt.Key_Enter):
            self._choose(self.index)
        elif Qt.Key_1 <= k <= Qt.Key_9:
            self._choose(k - Qt.Key_1)
        elif k in (Qt.Key_Left, Qt.Key_Up, Qt.Key_Backtab):
            self.step(-1)
        elif k in (Qt.Key_Right, Qt.Key_Down, Qt.Key_Tab):
            self.step(1)
        else:
            super().keyPressEvent(e)

    def mouseMoveEvent(self, e):
        i = self._card_at(e.position())
        if i != self.hover:
            self.hover = i
            self.setCursor(Qt.PointingHandCursor if i is not None else Qt.ArrowCursor)

    def mousePressEvent(self, e):
        if e.button() != Qt.LeftButton:
            return
        i = self._card_at(e.position())
        if i is None:
            self.close_panel()
        else:
            self.index = i
            self._choose(i)

    def changeEvent(self, e):
        if (e.type() == QEvent.ActivationChange and self.isVisible() and not self.isActiveWindow()
                and time.monotonic() - self.opened_at > GRACE):
            self.close_panel()
        super().changeEvent(e)

    # ── geometry ────────────────────────────────────────────────────────────
    def _centres(self):
        n = len(self.items)
        if n == 0:
            return []
        spacing = spacing_for(n)
        first = self.width() / 2 - spacing * (n - 1) / 2
        return [(first + i * spacing, CARD_Y) for i in range(n)]

    def _card_at(self, pos):
        for i, (cx, cy) in enumerate(self._centres()):
            if abs(pos.x() - cx) <= CARD_W * 0.6 and abs(pos.y() - cy) <= CARD_H * 0.6:
                return i
        return None

    # ── animation and painting ──────────────────────────────────────────────
    def _tick(self):
        now = time.monotonic()
        dt = min(0.05, now - self.clock_last)
        self.clock_last = now
        self.t += dt
        for i in range(len(self.amount)):
            target = 1.0 if i == self.index else 0.0
            self.amount[i] += (target - self.amount[i]) * min(1.0, dt * 12)
        self.update()

    def paintEvent(self, e):
        p = QPainter(self)
        p.setRenderHints(QPainter.Antialiasing | QPainter.TextAntialiasing | QPainter.SmoothPixmapTransform)
        current = self.items[self.index].type if self.items else None
        c1, c2 = type_colors(current)
        r = QRectF(self.rect()).adjusted(12, 12, -12, -12)

        p.setPen(Qt.NoPen)
        for i in range(9, 0, -1):               # soft coloured glow, as on Sticky's editor panel
            p.setBrush(with_alpha(c1, 6))
            p.drawRoundedRect(r.adjusted(-i, -i, i, i), 24 + i, 24 + i)
        bg = QLinearGradient(r.topLeft(), r.bottomRight())
        bg.setColorAt(0, QColor(30, 33, 58, 248))
        bg.setColorAt(1, QColor(11, 12, 26, 250))
        p.setBrush(bg)
        p.drawRoundedRect(r, 24, 24)
        wash = QRadialGradient(r.topLeft() + QPointF(90, 0), r.width() * 0.85)
        wash.setColorAt(0, with_alpha(c1, 60))
        wash.setColorAt(1, with_alpha(c1, 0))
        p.setBrush(wash)
        p.drawRoundedRect(r, 24, 24)
        border = QLinearGradient(r.topLeft(), r.bottomRight())
        border.setColorAt(0, with_alpha(c1, 230))
        border.setColorAt(0.5, with_alpha(c2, 70))
        border.setColorAt(1, with_alpha(c2, 200))
        p.setBrush(Qt.NoBrush)
        p.setPen(QPen(border, 1.6))
        p.drawRoundedRect(r, 24, 24)

        p.setFont(font(10, QFont.Bold, 2.4))
        p.setPen(QColor(c1).lighter(115))
        p.drawText(QRectF(30, 24, self.width() - 60, 18), Qt.AlignLeft | Qt.AlignVCenter, "LACT COPIEC")

        if not self.items:
            p.setFont(font(20, QFont.DemiBold))
            p.setPen(QColor(255, 255, 255))
            p.drawText(QRectF(0, 120, self.width(), 40), Qt.AlignCenter, "Nothing copied yet")
            p.setFont(font(12))
            p.setPen(QColor(220, 225, 255, 160))
            p.drawText(QRectF(0, 160, self.width(), 24), Qt.AlignCenter, "Copy some text, a link, an image or files")
        else:
            self._paint_cards(p)
            self._paint_footer(p)
        p.end()

    def _paint_cards(self, p):
        dpr = self.devicePixelRatioF()
        for i, (cx, cy) in enumerate(self._centres()):
            clip = self.items[i]
            focus = clamp(self.amount[i]) if i < len(self.amount) else 0.0
            hover = 0.12 if self.hover == i and i != self.index else 0.0
            scale = 0.86 + 0.14 * focus + hover
            p.save()
            p.translate(cx, cy)
            p.scale(scale, scale)
            p.setOpacity(0.55 + 0.45 * focus)
            pm, factor = self.cards.get(clip, 1.0, dpr)
            draw_card(p, clip.type, pm, factor, focus, hover, self.t, hash(clip.id), pinned=clip.pinned)
            p.restore()

            # the key that picks this card
            badge = QRectF(cx - CARD_W / 2 * scale, cy + CARD_H / 2 * scale + 10, 22, 22)
            p.setPen(Qt.NoPen)
            p.setBrush(type_colors(clip.type)[0] if focus > 0.5 else QColor(255, 255, 255, 30))
            p.drawEllipse(badge)
            p.setFont(font(11, QFont.Bold))
            p.setPen(QColor(255, 255, 255))
            p.drawText(badge, Qt.AlignCenter, str(i + 1))

            p.setFont(font(11, QFont.Medium))
            p.setPen(QColor(255, 255, 255, int(60 + 150 * focus)))
            p.drawText(QRectF(cx - 80, cy + CARD_H / 2 * scale + 10, 160, 22), Qt.AlignVCenter | Qt.AlignHCenter,
                       f"Copied {relative_time(clip.copied)}")

    def _paint_footer(self, p):
        p.setFont(font(11, QFont.Medium))
        p.setPen(QColor(220, 225, 255, 130))
        keys = "1" if len(self.items) == 1 else f"1–{len(self.items)}"
        p.drawText(QRectF(0, PANEL_H - 40, self.width(), 20), Qt.AlignCenter,
                   f"Enter paste  ·  {keys} pick  ·  Tab or ← → move  ·  Esc close")
