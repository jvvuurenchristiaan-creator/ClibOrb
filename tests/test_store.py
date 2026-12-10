"""Store round trips, de-duplication, archive and restore.

Run from the project root:  .venv/Scripts/python -m unittest discover -s tests
"""
import tempfile
import unittest
from pathlib import Path

from cliporb.store import ClipStore, digest_text


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_text_round_trip_is_exact(self):
        store = ClipStore(self.root)
        for text in ["hello", "  leading spaces\nsecond line\n", "\nstarts with newline", "# looks like a heading",
                     "line with: a colon and \"quotes\"", "ünïcode ✓ 😀", ""]:
            store.add("text", text.strip() or "x", text, digest_text("text", text))
        store.refresh()
        got = {c.digest: c.content for c in store.clips}
        for text in ["hello", "  leading spaces\nsecond line\n", "\nstarts with newline", "# looks like a heading",
                     "line with: a colon and \"quotes\"", "ünïcode ✓ 😀", ""]:
            self.assertEqual(got[digest_text("text", text)], text)

    def test_repeat_copy_moves_to_top_instead_of_duplicating(self):
        store = ClipStore(self.root)
        a, new_a = store.add("text", "a", "alpha", digest_text("text", "alpha"))
        b, _ = store.add("text", "b", "beta", digest_text("text", "beta"))
        self.assertTrue(new_a)
        again, new_again = store.add("text", "a", "alpha", digest_text("text", "alpha"))
        self.assertFalse(new_again)
        self.assertIs(again, a)
        self.assertEqual(len(store.clips), 2)
        self.assertIs(store.clips[0], a)

    def test_images_and_files_are_stored_as_assets(self):
        store = ClipStore(self.root)
        png = b"\x89PNG\r\n\x1a\nfake"
        clip, _ = store.add("image", "Image 4x4", "", digest_text("image", "x"), blobs=[(".png", png)])
        self.assertTrue((self.root / clip.assets[0]).read_bytes() == png)
        src = self.root / "report (final).pdf"
        src.write_bytes(b"%PDF-1.4 test")
        fclip, _ = store.add("file", "report", "", digest_text("file", str(src)), copies=[src])
        self.assertEqual(len(fclip.assets), 1)
        store.refresh()
        reloaded = {c.type: c for c in store.clips}
        self.assertEqual(reloaded["image"].assets, clip.assets)
        self.assertEqual(reloaded["file"].assets, fclip.assets)
        self.assertEqual(store.paths(reloaded["file"])[0].read_bytes(), b"%PDF-1.4 test")
        self.assertIn("report%20%28final%29.pdf", reloaded["file"].content)

    def test_archive_and_restore(self):
        store = ClipStore(self.root)
        clip, _ = store.add("text", "keep me", "body", digest_text("text", "body"))
        store.archive(clip)
        self.assertEqual(store.clips, [])
        self.assertTrue(clip.archived_path.exists())
        store.refresh()
        self.assertEqual(store.clips, [])                # archived clips are not on the board
        store.restore(clip)
        self.assertEqual(store.clips[0].content, "body")
        store.refresh()
        self.assertEqual(len(store.clips), 1)

    def test_damaged_file_is_skipped(self):
        store = ClipStore(self.root)
        store.add("text", "ok", "fine", digest_text("text", "fine"))
        (store.folder / "broken.md").write_text("no front matter here", encoding="utf-8")
        store.refresh()
        self.assertEqual([c.content for c in store.clips], ["fine"])


if __name__ == "__main__":
    unittest.main()
