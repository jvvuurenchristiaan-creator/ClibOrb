"""History limit: the newest unpinned clips are kept, older ones are deleted, permanent clips are never removed.

Run from the project root:  .venv/Scripts/python -m unittest discover -s tests
"""
import tempfile
import time
import unittest
from pathlib import Path

from cliporb.store import ClipStore, digest_bytes, digest_text


def text_clip(store, name):
    clip, _ = store.add("text", name, name, digest_text("text", name))
    time.sleep(0.002)                       # keep last-used times distinct
    return clip


class LimitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def md_files(self):
        return sorted(p.name for p in (self.root / "clips").glob("*.md"))

    def test_keeps_only_the_newest_unpinned_clips_and_deletes_the_rest(self):
        store = ClipStore(self.root, limit=3)
        for name in ["one", "two", "three", "four", "five"]:
            text_clip(store, name)
        self.assertEqual([c.title for c in store.clips], ["five", "four", "three"])
        self.assertEqual(len(self.md_files()), 3)     # the two oldest files are gone from disk

    def test_permanent_clips_are_not_counted_and_are_never_removed(self):
        store = ClipStore(self.root, limit=2)
        oldest = text_clip(store, "keep-me")
        store.set_pinned(oldest, True)
        for name in ["a", "b", "c", "d"]:
            text_clip(store, name)
        titles = [c.title for c in store.clips]
        self.assertEqual(titles[0], "keep-me")        # permanent, first in the list
        self.assertEqual(titles[1:], ["d", "c"])      # two unpinned kept
        self.assertTrue(oldest.path.exists())
        self.assertEqual(len(self.md_files()), 3)

    def test_deleting_removes_clipOrb_copies_but_never_original_files(self):
        store = ClipStore(self.root, limit=1)
        png = b"\x89PNG fake image"
        image, _ = store.add("image", "Image 1x1", "", digest_bytes("image", png), blobs=[(".png", png)])
        image_copy = self.root / image.assets[0]            # captured now: the image is deleted once the file arrives
        self.assertTrue(image_copy.exists())
        original = self.root / "outside" / "report.pdf"
        original.parent.mkdir()
        original.write_bytes(b"%PDF original")
        copied_src = self.root / "outside" / "notes.txt"
        copied_src.write_bytes(b"notes")
        file_clip, _ = store.add("file", "notes.txt", "", digest_text("file", "n"), copies=[copied_src],
                                 refs=[original])
        self.assertEqual([c.type for c in store.clips], ["file"])
        self.assertFalse(image_copy.exists())               # ClipOrb's image copy was deleted
        self.assertTrue(original.exists())                  # the file that was referenced is untouched
        self.assertTrue(copied_src.exists())                # the source the copy came from is untouched

    def test_the_limit_is_applied_when_the_app_starts(self):
        store = ClipStore(self.root, limit=10)
        for i in range(10):
            text_clip(store, f"item {i}")
        reopened = ClipStore(self.root, limit=4)
        self.assertEqual(len(reopened.clips), 4)
        self.assertEqual(len(self.md_files()), 4)

    def test_restoring_an_archived_clip_does_not_delete_it_straight_away(self):
        store = ClipStore(self.root, limit=2)
        a = text_clip(store, "a")
        text_clip(store, "b")
        store.archive(a)
        store.restore(a)
        self.assertIn("a", [c.title for c in store.clips])
        self.assertTrue(a.path.exists())


if __name__ == "__main__":
    unittest.main()
