"""Watches the Windows clipboard and records each new copy: text, links, images and copied files."""
import re
import time
from pathlib import Path

from PySide6.QtCore import QBuffer, QIODevice, QObject, Signal

from . import winpaste
from .store import digest_bytes, digest_text

LINK_RE = re.compile(r"^https?://\S+$", re.I)
# Password managers mark what they copy with a registered clipboard format. ClipOrb leaves those copies out.
SECRET_FORMATS = ("ExcludeClipboardContentFromMonitorProcessing",)


class ClipboardWatcher(QObject):
    recorded = Signal(object)                   # the Clip that was just added, or moved to the top

    def __init__(self, store, clipboard, max_copy_bytes):
        super().__init__()
        self.store = store
        self.clipboard = clipboard
        self.max_copy_bytes = max_copy_bytes
        self.paused = False
        self._ignore_until = 0.0
        self._last_digest = None                # Windows often announces one copy two or three times
        self._last_at = 0.0
        self.clipboard.dataChanged.connect(self._on_changed)

    def ignore_next(self, seconds=1.0):
        """Call just before ClipOrb writes to the clipboard, so its own paste is not recorded again."""
        self._ignore_until = time.monotonic() + seconds

    def _on_changed(self):
        if self.paused or time.monotonic() < self._ignore_until:
            return
        if winpaste.clipboard_is_secret():
            return
        mime = self.clipboard.mimeData()
        if mime is None or any(f in mime.formats() for f in SECRET_FORMATS):
            return
        try:
            captured = self.read(mime)
            if captured is None:
                return
            now = time.monotonic()
            if captured["digest"] == self._last_digest and now - self._last_at < 2.0:
                return                          # the same copy announced again: already recorded
            self._last_digest, self._last_at = captured["digest"], now
            clip, _ = self.store.add(**captured)
        except (OSError, UnicodeError, ValueError):
            return                              # a copy we cannot save is skipped, never fatal
        self.recorded.emit(clip)

    def read(self, mime):
        """Describe the clipboard as keyword arguments for ClipStore.add, or None when there is nothing to keep."""
        if mime.hasUrls():
            local = [Path(u.toLocalFile()) for u in mime.urls() if u.isLocalFile()]
            local = [p for p in local if p.exists()]
            if local:
                return self._files(local)
        text = mime.text() if mime.hasText() else ""
        if mime.hasImage() and not text.strip():
            return self._image()
        if text.strip():
            return self._text(text)
        return None

    @staticmethod
    def _text(text):
        stripped = text.strip()
        if LINK_RE.match(stripped):
            return dict(kind="link", title=stripped, text=stripped, digest=digest_text("link", stripped))
        first = next((line.strip() for line in text.splitlines() if line.strip()), "Text")
        return dict(kind="text", title=first, text=text, digest=digest_text("text", text))

    def _image(self):
        image = self.clipboard.image()
        if image.isNull():
            return None
        buf = QBuffer()
        buf.open(QIODevice.WriteOnly)
        if not image.save(buf, "PNG"):
            return None
        data = bytes(buf.data())
        if len(data) > self.max_copy_bytes:
            return None
        return dict(kind="image", title=f"Image {image.width()} × {image.height()}", text="",
                    digest=digest_bytes("image", data), blobs=[(".png", data)])

    def _files(self, paths):
        total = 0
        fingerprint = []
        for p in paths:
            try:
                st = p.stat()
                size, mtime = (st.st_size, st.st_mtime_ns) if p.is_file() else (0, 0)
            except OSError:
                size, mtime = 0, 0
            total += size
            fingerprint.append(f"{p}|{size}|{mtime}")
        copy_ok = total <= self.max_copy_bytes
        copies = [p for p in paths if p.is_file()] if copy_ok else []
        refs = [p for p in paths if p not in copies]         # folders, and anything too big to copy
        names = [p.name or str(p) for p in paths]
        title = names[0] if len(names) == 1 else f"{len(names)} files: " + ", ".join(names)
        return dict(kind="file", title=title, text="", digest=digest_text("file", "\n".join(fingerprint)),
                    copies=copies, refs=refs)
