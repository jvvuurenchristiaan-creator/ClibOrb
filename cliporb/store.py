"""Clipboard history on disk. Each copy becomes one Markdown file in clips/; images and copied files go to clips/assets/.

Order: permanent (pinned) clips first, by priority; then the rest, by when they were last used.
"""
import hashlib
import json
import os
import re
import shutil
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from .theme import CLIP_TYPES


def _now():
    return datetime.now().replace(microsecond=0)


def week_folder_name(when):
    """e.g. '2026-W46 (09 Nov - 15 Nov 2026)' — ISO week, Monday to Sunday."""
    year, week, _ = when.isocalendar()
    monday = when.date() - timedelta(days=when.weekday())
    sunday = monday + timedelta(days=6)
    return f"{year}-W{week:02d} ({monday:%d %b} - {sunday:%d %b %Y})"


def digest_bytes(kind, data):
    return hashlib.sha256(kind.encode() + b"\0" + data).hexdigest()


def digest_text(kind, text):
    return digest_bytes(kind, text.encode("utf-8", "replace"))


def one_line(value, limit=120):
    return " ".join(str(value).split())[:limit]


def safe_name(name):
    return re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", name)[:80] or "file"


@dataclass
class Clip:
    type: str                                   # text | link | image | file
    title: str
    content: str = ""                           # the Markdown body: the text itself, or an image / file list
    id: str = field(default_factory=lambda: uuid.uuid4().hex[:8])
    created: datetime = field(default_factory=_now)   # first copy
    copied: datetime = field(default_factory=_now)    # latest copy
    digest: str = ""                            # fingerprint of the content, used to spot repeat copies
    assets: list = field(default_factory=list)  # files ClipOrb copied, relative to the project root
    refs: list = field(default_factory=list)    # original paths of files too big to copy
    pinned: bool = False                        # a permanent clip: always listed first
    pin_order: int = 0                          # 1 is the top permanent clip; only meaningful when pinned
    used: datetime | None = None                # the last time it was pasted out of ClipOrb
    path: Path | None = None                    # the .md file while the clip is on the board
    archived_path: Path | None = None           # the .md file while the clip is archived

    def last_used(self):
        """When the clip last mattered: its latest copy or paste, whichever is later."""
        return max(self.copied, self.used) if self.used else self.copied


class ClipStore:
    def __init__(self, root, limit=50):
        self.root = Path(root)
        self.limit = limit                      # how many unpinned clips to keep; permanent clips are extra
        self.folder = self.root / "clips"
        self.assets = self.folder / "assets"
        self.archive_folder = self.folder / "archive"
        self.assets.mkdir(parents=True, exist_ok=True)
        self.clips = []
        self.refresh()

    # ── reading ─────────────────────────────────────────────────────────────
    def refresh(self):
        clips = []
        for path in self.folder.glob("*.md"):
            try:
                clips.append(self._parse(path))
            except (OSError, UnicodeDecodeError, ValueError):
                continue                        # a damaged file is skipped, never fatal
        self.clips = clips
        self._resort()
        self._enforce_limit()                   # starting the app also tidies the history

    def paths(self, clip):
        """Files to put on the clipboard for a file or image clip: the stored copies, else the originals."""
        existing = [self.root / rel for rel in clip.assets if (self.root / rel).exists()]
        if existing:
            return existing
        return [Path(p) for p in clip.refs if Path(p).exists()]

    def pinned_in_order(self):
        return sorted((c for c in self.clips if c.pinned), key=lambda c: (c.pin_order, c.created))

    # ── permanent clips and last-used order ─────────────────────────────────
    def set_pinned(self, clip, on):
        """Make a clip permanent (it goes to the bottom of the permanent list) or take it out again."""
        if clip.pinned == bool(on) or clip.path is None:
            return
        if on:
            clip.pinned = True
            clip.pin_order = 1 + max((c.pin_order for c in self.clips if c.pinned), default=0)
            self._write(clip.path, clip)
        else:
            clip.pinned, clip.pin_order = False, 0
            self._write(clip.path, clip)
            self._renumber_pins()
        self._resort()

    def move_pin(self, clip, delta):
        """Move a permanent clip one place up (delta -1) or down (delta +1) in priority. True when it moved."""
        if not clip.pinned:
            return False
        ordered = self.pinned_in_order()
        i = ordered.index(clip)
        j = i + delta
        if not 0 <= j < len(ordered):
            return False
        ordered[i], ordered[j] = ordered[j], ordered[i]
        self._renumber_pins(ordered)
        self._resort()
        return True

    def mark_used(self, clip):
        """A paste out of ClipOrb counts as a use, which moves an unpinned clip up the list."""
        if clip.path is None:
            return
        clip.used = datetime.now()
        self._write(clip.path, clip)
        self._resort()

    # ── writing ─────────────────────────────────────────────────────────────
    def add(self, kind, title, text, digest, blobs=(), copies=(), refs=()):
        """Record one copy and return (clip, is_new).

        blobs: (suffix, bytes) pairs written into assets/ (images).
        copies: existing files copied into assets/ (files).
        refs: original paths kept by reference because they are too big to copy.
        A copy of something already on the board moves that clip to the top of its group instead of adding a duplicate.
        """
        for clip in self.clips:
            if clip.digest == digest:
                clip.copied = datetime.now()
                self._write(clip.path, clip)
                self._resort()
                return clip, False

        now = _now()
        stamp = now.strftime("%Y%m%d-%H%M%S")
        cid = uuid.uuid4().hex[:8]
        clip = Clip(type=kind, title=one_line(title, 80) or CLIP_TYPES[kind]["label"],
                    id=cid, created=now, copied=datetime.now(), digest=digest)

        for suffix, data in blobs:
            target = self.assets / f"{stamp}-{cid}{suffix}"
            target.write_bytes(data)
            clip.assets.append(self._rel(target))
        for src in copies:
            target = self.assets / f"{stamp}-{cid}-{safe_name(Path(src).name)}"
            shutil.copy2(src, target)
            clip.assets.append(self._rel(target))
        clip.refs = [str(p) for p in refs]

        clip.content = self._body(kind, text, clip)
        clip.path = self.folder / f"{stamp}-{cid}.md"
        self._write(clip.path, clip)
        self.clips.append(clip)
        self._resort()
        self._enforce_limit()
        return clip, True

    def open_target(self, clip):
        """What 'open' should launch: the image or the first copied file, else the clip's Markdown file."""
        if clip.type in ("image", "file"):
            paths = self.paths(clip)
            return paths[0] if paths else None
        return clip.path or clip.archived_path

    def archive(self, clip):
        """Move a clip's Markdown file out of the board into archive/<week>/. Assets stay where they are."""
        folder = self.archive_folder / week_folder_name(_now())
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / clip.path.name
        os.replace(clip.path, target)
        clip.archived_path, clip.path = target, None
        self.clips.remove(clip)                 # its priority number is kept, so a restore returns it to its place
        return target

    def restore(self, clip):
        """Undo an archive: put the clip back on the board, in its place in the order."""
        target = self.folder / clip.archived_path.name
        os.replace(clip.archived_path, target)
        archived_dir = clip.archived_path.parent
        if archived_dir.exists() and not any(archived_dir.iterdir()):
            archived_dir.rmdir()
        clip.path, clip.archived_path = target, None
        self.clips.append(clip)
        self._renumber_pins()                   # a restored permanent clip gets its place back without gaps
        self._resort()

    # ── internals ───────────────────────────────────────────────────────────
    def _enforce_limit(self):
        """Keep the newest `limit` unpinned clips. Older ones are deleted, with ClipOrb's own copies of their
        images and files. Permanent clips are never counted or removed, and the original files you copied are
        never touched."""
        loose = [c for c in self.clips if not c.pinned]     # newest used first, by _resort
        for clip in loose[self.limit:]:
            self._delete(clip)
            self.clips.remove(clip)

    def _delete(self, clip):
        if clip.path is not None:
            clip.path.unlink(missing_ok=True)
            clip.path = None
        for rel in clip.assets:
            target = self.root / rel
            if target.is_file() and self.assets in target.parents:   # only ClipOrb's own copies
                target.unlink(missing_ok=True)
        clip.assets = []

    def _resort(self):
        """The one place the order is decided: permanent clips by priority, then the rest by last use."""
        pinned = self.pinned_in_order()
        loose = sorted((c for c in self.clips if not c.pinned), key=lambda c: c.last_used(), reverse=True)
        self.clips = pinned + loose

    def _renumber_pins(self, ordered=None):
        """Give the permanent clips priorities 1..n in the given order, writing only the ones that changed."""
        ordered = self.pinned_in_order() if ordered is None else ordered
        for n, clip in enumerate(ordered, 1):
            if clip.pin_order != n:
                clip.pin_order = n
                if clip.path is not None:
                    self._write(clip.path, clip)

    def _rel(self, path):
        return path.relative_to(self.root).as_posix()

    @staticmethod
    def _body(kind, text, clip):
        if kind == "image":
            link = quote(clip.assets[0]) if clip.assets else ""
            return f"![{clip.title}]({link})" if link else clip.title
        if kind == "file":
            lines = []
            for rel in clip.assets:
                original = re.sub(r"^\d{8}-\d{6}-[0-9a-f]{8}-", "", Path(rel).name)   # drop ClipOrb's prefix
                lines.append(f"- [{original}]({quote(rel)})")
            for ref in clip.refs:
                lines.append(f"- {ref}  (kept by reference, too large to copy)")
            return "\n".join(lines)
        return text

    def _parse(self, path):
        text = path.read_text(encoding="utf-8")
        m = re.match(r"^---\n(.*?)\n---[ \t]*\n", text, re.S)
        if not m:
            raise ValueError("no front matter")
        meta = {}
        for line in m.group(1).splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                meta[k.strip()] = v.strip()

        title = meta.get("title", "")
        body = text[m.end():]
        heading = f"\n# {title}\n"
        if body.startswith(heading):
            body = body[len(heading):]
        if body.startswith("\n"):
            body = body[1:]
        if body.endswith("\n"):
            body = body[:-1]

        kind = meta.get("type", "text")
        if kind not in CLIP_TYPES:
            kind = "text"
        try:
            pin_order = int(meta.get("pin_order") or 0)
        except ValueError:
            pin_order = 0
        return Clip(
            type=kind,
            title=title,
            content=body,
            id=meta.get("id") or uuid.uuid4().hex[:8],
            created=_parse_dt(meta.get("created")) or _now(),
            copied=_parse_dt(meta.get("copied")) or _parse_dt(meta.get("created")) or _now(),
            digest=meta.get("digest", ""),
            assets=json.loads(meta.get("assets") or "[]"),
            refs=json.loads(meta.get("refs") or "[]"),
            pinned=meta.get("pinned", "no") == "yes",
            pin_order=pin_order,
            used=_parse_dt(meta.get("used")),
            path=path,
        )

    def _write(self, target, clip):
        fields = (
            ("id", clip.id),
            ("type", clip.type),
            ("title", one_line(clip.title, 200)),
            ("created", clip.created.isoformat()),
            ("copied", clip.copied.isoformat()),
            ("digest", clip.digest),
            ("assets", json.dumps(clip.assets)),
            ("refs", json.dumps(clip.refs)),
            ("pinned", "yes" if clip.pinned else "no"),
            ("pin_order", str(clip.pin_order)),
            ("used", clip.used.isoformat() if clip.used else ""),
        )
        head = "".join(f"{k}: {v}\n" for k, v in fields)
        text = f"---\n{head}---\n\n# {one_line(clip.title, 200)}\n\n{clip.content}\n"
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(text, encoding="utf-8")
        os.replace(tmp, target)


def _parse_dt(value):
    try:
        return datetime.fromisoformat(value.strip()) if value else None
    except ValueError:
        return None
