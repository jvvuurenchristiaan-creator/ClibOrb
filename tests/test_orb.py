"""The orb opens on a hold, not on a passing mouse: the pointer must rest on the orb for the whole dwell.

Run from the project root:  .venv/Scripts/python -m unittest discover -s tests
"""
import os
import unittest
from unittest import mock

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")   # no real window, no real cursor, no display needed

from PySide6.QtCore import QEvent, QPoint, QPointF, Qt          # noqa: E402
from PySide6.QtGui import QMouseEvent                           # noqa: E402
from PySide6.QtWidgets import QApplication                      # noqa: E402
from PySide6.QtTest import QTest                                # noqa: E402

from cliporb.orb import DWELL_MS, OrbWidget                     # noqa: E402

SHORT = 300                             # a 300 ms hold keeps the tests quick; the logic is the same


def mouse_event(kind, button):
    pos = QPointF(5, 5)
    return QMouseEvent(kind, pos, pos, button, button, Qt.NoModifier)


class DwellTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            cls.app = QApplication.instance() or QApplication([])
        except Exception as err:        # a machine without a usable Qt platform: skip instead of failing
            raise unittest.SkipTest(f"Qt cannot start here: {err}")

    def setUp(self):
        self.orb = OrbWidget(dwell_ms=SHORT)
        self.fired = []
        self.orb.activated.connect(lambda: self.fired.append(True))
        # The tests drive the hold directly; the pointer is not really over the orb.
        self.orb.pointer_near = lambda: True

    def tearDown(self):
        self.orb.hide_orb()
        self.orb.deleteLater()

    # ── the hold itself ─────────────────────────────────────────────────────
    def test_the_default_hold_is_two_seconds(self):
        self.assertEqual(DWELL_MS, 2000)
        self.assertEqual(OrbWidget().dwell_ms, 2000)

    def test_resting_on_the_orb_for_the_whole_hold_opens_the_wheel(self):
        self.orb.enterEvent(None)
        QTest.qWait(SHORT // 2)
        self.assertEqual(self.fired, [])            # half a hold is not enough
        QTest.qWait(SHORT)                          # ... and now it is
        self.assertEqual(self.fired, [True])

    def test_a_passing_mouse_does_not_open_the_wheel(self):
        self.orb.enterEvent(None)
        QTest.qWait(SHORT // 4)
        self.orb.leaveEvent(None)                   # brushed past on the way somewhere else
        QTest.qWait(SHORT * 3)
        self.assertEqual(self.fired, [])

    def test_leaving_and_coming_back_starts_the_hold_again(self):
        self.orb.enterEvent(None)
        QTest.qWait(SHORT // 2)
        self.orb.leaveEvent(None)
        self.orb.enterEvent(None)
        QTest.qWait(SHORT // 2)
        self.assertEqual(self.fired, [])            # the first, half-finished hold does not count
        QTest.qWait(SHORT)
        self.assertEqual(self.fired, [True])

    def test_an_orb_shown_under_the_pointer_waits_for_it_to_leave_first(self):
        self.orb.show_orb()                         # e.g. the wheel just closed, pointer still parked on the orb
        self.orb.enterEvent(None)
        QTest.qWait(SHORT * 2)
        self.assertEqual(self.fired, [])            # it must move away and come back

    def test_a_click_still_opens_the_wheel_at_once(self):
        self.orb.mousePressEvent(mouse_event(QEvent.MouseButtonPress, Qt.LeftButton))
        self.assertEqual(self.fired, [True])

    def test_a_dwell_of_zero_opens_the_wheel_on_the_first_touch(self):
        orb = OrbWidget(dwell_ms=0)             # the escape hatch: back to opening on touch
        fired = []
        orb.activated.connect(lambda: fired.append(True))
        orb.pointer_near = lambda: True
        orb.enterEvent(None)
        QTest.qWait(50)
        orb.hide_orb()
        self.assertEqual(fired, [True])

    # ── what counts as "on the orb" ────────────────────────────────────────
    def test_only_the_ball_counts_not_the_empty_window_around_it(self):
        self.orb.move(400, 400)                     # the ball sits in the middle of a 104 x 104 window
        centre = self.orb.center_global()
        for offset, expected in [(QPoint(0, 0), True), (QPoint(30, 0), True),
                                 (QPoint(0, 70), False), (QPoint(-48, -48), False)]:
            with mock.patch("cliporb.orb.QCursor") as cursor:
                cursor.pos.return_value = centre + offset
                actual = OrbWidget.pointer_near(self.orb)
            self.assertEqual(actual, expected, f"pointer at {offset}")

    # ── the ring that shows the wait ───────────────────────────────────────
    def test_the_ring_stays_empty_until_the_pointer_rests_on_the_orb(self):
        self.assertEqual(self.orb.dwell_progress(), 0.0)
        self.orb.enterEvent(None)
        QTest.qWait(SHORT // 3)
        self.assertGreater(self.orb.dwell_progress(), 0.05)     # filling up while the pointer stays put
        self.assertLess(self.orb.dwell_progress(), 1.0)
        self.orb.leaveEvent(None)
        self.assertEqual(self.orb.dwell_progress(), 0.0)        # and gone the moment it leaves

    def test_a_dragged_orb_stops_the_hold(self):
        self.orb.enterEvent(None)
        self.orb.drag = (QPoint(0, 0), self.orb.pos())          # right press held: the user is moving the orb
        self.orb._fire()
        self.assertEqual(self.fired, [])


if __name__ == "__main__":
    unittest.main()
