"""Permanent clips and last-used order.

Run from the project root:  .venv/Scripts/python -m unittest discover -s tests
"""
import tempfile
import time
import unittest
from pathlib import Path

from cliporb.store import ClipStore, digest_text


def text_clip(store, name):
    clip, _ = store.add("text", name, name, digest_text("text", name))
    time.sleep(0.002)                       # keep copy times distinct on fast machines
    return clip


class OrderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.store = ClipStore(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def titles(self):
        return [c.title for c in self.store.clips]

    def test_unpinned_clips_are_ordered_by_last_copy_then_last_use(self):
        a = text_clip(self.store, "a")
        text_clip(self.store, "b")
        text_clip(self.store, "c")
        self.assertEqual(self.titles(), ["c", "b", "a"])
        self.store.mark_used(a)                       # an old clip pasted again moves to the top
        self.assertEqual(self.titles(), ["a", "c", "b"])

    def test_pinned_clips_come_first_in_priority_order(self):
        a = text_clip(self.store, "a")
        text_clip(self.store, "b")
        c = text_clip(self.store, "c")
        self.store.set_pinned(a, True)                # appended at the bottom of the permanent list
        self.store.set_pinned(c, True)
        self.assertEqual(self.titles(), ["a", "c", "b"])
        self.assertEqual([x.pin_order for x in self.store.pinned_in_order()], [1, 2])

    def test_move_pin_changes_priority_and_refuses_to_leave_the_list(self):
        a = text_clip(self.store, "a")
        b = text_clip(self.store, "b")
        self.store.set_pinned(a, True)
        self.store.set_pinned(b, True)
        self.assertTrue(self.store.move_pin(b, -1))
        self.assertEqual(self.titles()[:2], ["b", "a"])
        self.assertEqual((b.pin_order, a.pin_order), (1, 2))
        self.assertFalse(self.store.move_pin(b, -1))  # already top
        self.assertFalse(self.store.move_pin(a, +1))  # already bottom
        self.assertFalse(self.store.move_pin(text_clip(self.store, "loose"), -1))   # not permanent

    def test_unpinning_closes_the_gap_in_priorities(self):
        a = text_clip(self.store, "a")
        b = text_clip(self.store, "b")
        c = text_clip(self.store, "c")
        for clip in (a, b, c):
            self.store.set_pinned(clip, True)
        self.store.set_pinned(b, False)
        self.assertEqual([x.title for x in self.store.pinned_in_order()], ["a", "c"])
        self.assertEqual([x.pin_order for x in self.store.pinned_in_order()], [1, 2])
        self.assertEqual(b.pin_order, 0)

    def test_pins_and_order_survive_a_restart(self):
        a = text_clip(self.store, "a")
        b = text_clip(self.store, "b")
        self.store.set_pinned(b, True)
        self.store.set_pinned(a, True)
        self.store.move_pin(a, -1)
        before = self.titles()
        reopened = ClipStore(self.root)
        self.assertEqual([c.title for c in reopened.clips], before)
        self.assertEqual([c.pinned for c in reopened.clips[:2]], [True, True])

    def test_archiving_and_restoring_a_permanent_clip_keeps_its_place(self):
        a = text_clip(self.store, "a")
        b = text_clip(self.store, "b")
        self.store.set_pinned(a, True)
        self.store.set_pinned(b, True)
        self.store.archive(a)
        self.assertEqual(self.titles(), ["b"])
        self.store.restore(a)
        self.assertEqual(self.titles()[:2], ["a", "b"])
        self.assertEqual([c.pin_order for c in self.store.pinned_in_order()], [1, 2])

    def test_repeat_copy_of_a_permanent_clip_keeps_it_permanent(self):
        a = text_clip(self.store, "a")
        self.store.set_pinned(a, True)
        again, is_new = self.store.add("text", "a", "a", digest_text("text", "a"))
        self.assertFalse(is_new)
        self.assertTrue(again.pinned)
        self.assertEqual(self.titles()[0], "a")

    def test_clips_written_before_this_version_load_as_unpinned(self):
        a = text_clip(self.store, "legacy")
        text = a.path.read_text(encoding="utf-8")
        stripped = "".join(line for line in text.splitlines(keepends=True)
                           if not line.startswith(("pinned:", "pin_order:", "used:")))
        a.path.write_text(stripped, encoding="utf-8")
        reopened = ClipStore(self.root)
        self.assertEqual(len(reopened.clips), 1)
        self.assertFalse(reopened.clips[0].pinned)
        self.assertIsNone(reopened.clips[0].used)


if __name__ == "__main__":
    unittest.main()
