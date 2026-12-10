# ClipOrb

**A clipboard manager for Windows, written in pure Python.** It looks and moves like [Sticky Orb](../Sticky/README.md): a glowing orb waits in the top-right corner, and resting the mouse on it for two seconds opens a wheel of your recent copies.

Every copy is saved to disk:

- **Text and links** become Markdown files, one per copy.
- **Images** are saved as PNG files, and **copied files** are copied into an assets folder, so they survive if the original is moved or deleted.

## Using it

| Action | How |
|---|---|
| Open the wheel on the top item | **Ctrl+1** (set in `settings.json`). Press it again to move the highlight on |
| Make a copy permanent | Click **★** in the hub, or press **P** on the focused copy. Permanent copies wear a gold star |
| Move a permanent copy up or down | **▲** / **▼** in the hub, or **Alt+↑** / **Alt+↓**. The highlight follows the copy |
| Quick paste popup | Tray menu → **Quick paste**. Shows the first `quick_count` copies (5 by default), numbered **1** to **5** |
| Pick a copy in the popup | Its number, or **Tab** / **← →** to highlight it and **Enter** |
| Cancel the quick paste | **Esc**, or click outside |
| Open the full wheel | Rest the pointer on the orb for 2 seconds (a ring fills round it as you hold), click the orb, or click the tray icon |
| Spin the wheel | Mouse wheel, drag, or **← →** |
| Paste from the wheel | Click the focused card, double-click a card, or **Enter** |
| Archive a copy | Hover over a card and click **×** (or **Delete**); **Ctrl+Z** brings it back |
| Filter by type | Pills at the bottom, or **0** (all), **1** Text, **2** Link, **3** Image, **4** File |
| Menu | Right-click the orb, the wheel or the tray icon. **Pause capturing** stops recording |

**Order.** Permanent copies come first, by priority: 1 is the top. Everything else follows, most recently used first. Copying something again, or pasting it from ClipOrb, counts as a use.

Selecting an item pastes it into the window you were using before the hotkey or the orb opened.
If Windows refuses to hand focus back to that window, ClipOrb leaves the item on the clipboard and tells you to press Ctrl+V.

Copies from password managers are skipped: those apps mark secrets with the `ExcludeClipboardContentFromMonitorProcessing` clipboard format, and ClipOrb respects it.

## Where things are stored

```
ClipOrb/
├── clips/                                   ← the history
│   ├── 20261112-101500-1a2b3c4d.md          ← one Markdown file per text or link copy
│   ├── 20261112-101712-5e6f7a8b.md          ← and one per image or file copy, pointing at the asset
│   ├── assets/                              ← PNG images and copied files
│   │   ├── 20261112-101712-5e6f7a8b.png
│   │   └── 20261112-101900-9c0d1e2f-report.pdf
│   └── archive/                             ← copies closed with ×, grouped by ISO week
├── settings.json                            ← hotkey and limits (created on first run)
└── orb.json                                 ← where you dragged the orb
```

A text clip is a plain Markdown file with front matter:

```markdown
---
id: 1a2b3c4d
type: text
title: Plan the week
created: 2026-11-12T10:15:00
copied: 2026-11-12T10:15:00
digest: 3f9c…
assets: []
refs: []
pinned: no
pin_order: 0
used:
---

# Plan the week

- [ ] Clear the inbox
- [x] Book flights
```

Copying the same thing again moves its existing entry to the top instead of adding a duplicate.
Nothing is deleted automatically; archived copies stay in `clips/archive/`.

## Settings

`settings.json` is written with these defaults on first run:

```json
{
  "hotkey": "Ctrl+1",
  "quick_count": 5,
  "max_copy_mb": 200,
  "history_limit": 50,
  "orb_dwell_ms": 2000
}
```

- **hotkey**: any combination such as `Ctrl+Shift+C`, `Win+Shift+V` or `F9`. Restart ClipOrb after changing it.
- **quick_count**: how many copies the Quick paste popup shows, 1 to 6. The popup widens to fit them.
- **max_copy_mb**: files and images larger than this are not copied into `assets/`. Their original path is kept instead.
- **orb_dwell_ms**: how long the pointer must rest on the orb before the wheel opens, 2000 (2 seconds) by default. Leaving the orb early cancels the wait, and the orb has to leave and come back after the wheel closes. `0` opens the wheel as soon as the pointer touches the orb; anything above `0` is clamped to at least 0.2 seconds. Clicking the orb and pressing the hotkey always open the wheel straight away.
- **history_limit**: how many unpinned copies to keep, 50 by default. When a new copy pushes the history past this, the least recently used copies are deleted, with ClipOrb's own copies of their images and files. Permanent copies are never counted or deleted, and the original files you copied are never touched. The limit is also applied when ClipOrb starts.

## Running it

From source (needs Python 3.10+):

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt
.venv\Scripts\pythonw ClipOrb.pyw
```

Or double-click **`Start ClipOrb.bat`**, which creates the virtual environment the first time.

Run the tests from the project folder:

```bash
.venv\Scripts\python -m unittest discover -s tests
```

## Building and signing the exe

`build_exe.bat` produces `ClipOrb.exe` in the project root with PyInstaller (`--onefile --windowed`).

Signing is a separate step applied to that build output, never to the source. Always
`build → sign → verify → publish that hash`; signing first and rebuilding after would leave the
signature attached to bytes that no longer exist. [Sigapp.md](Sigapp.md) is the full playbook.

```bat
build_exe.bat
sign.bat -Thumbprint 8A3F1C0B9D2E4F5A6B7C8D9E0F1A2B3C4D5E6F70
```

`sign.bat` also takes `-Subject "CN=Your Name"` or `-PfxPath C:\keys\app.pfx`, and `-ExePath` when the
exe is not the only one in the root. It signs with SHA-256 and an RFC 3161 timestamp, then prints the
**post-sign** SHA-256 — that is the hash to publish, because signing changes the file.

The certificate is the one input the repository cannot supply. Without a CA-issued code-signing
certificate, a self-signed one can be made for testing:

```powershell
$cert = New-SelfSignedCertificate -Type CodeSigningCert `
    -Subject "CN=ClipOrb (Internal Test)" -CertStoreLocation Cert:\CurrentUser\My
.\sign.bat -Thumbprint $cert.Thumbprint
```

A build signed that way reads `UnknownError` with "not trusted by the trust provider" instead of
`Valid`, and `signtool verify /pa` fails. That is correct: never publish a self-signed build — it silences
nothing and looks worse than unsigned. Swap in the real certificate and re-sign before shipping.

## Project structure

```
cliporb/
├── app.py       # the controller: orb, wheel, quick panel, tray, paste, single instance
├── capture.py   # reads each new clipboard copy: text, links, images, files
├── store.py     # Markdown clips, assets, de-duplication, archive and restore
├── hotkey.py    # the global hotkey (Win32 RegisterHotKey)
├── winpaste.py  # hands focus back to the previous window and sends Ctrl+V
├── wheel.py     # the clip wheel
├── quick.py     # the Ctrl+1 popup with the newest copies
├── orb.py       # the launcher orb
├── gfx.py       # card, thumbnail and orb painting
└── theme.py     # colours, fonts and easing (shared with Sticky Orb's look)
ClipOrb.pyw      # entry point
tests/           # store tests
Tools/           # Sign-Exe.ps1, the Authenticode signing script
sign.bat         # signs a built exe; see Sigapp.md
```
