"""Prepare or verify the complete Markveil documentation media set."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[1]
SECONDS = 22
DEMO = "docs/demo/markveil-clipboard-boards"
GUIDES = {
    "docs/clipboard.md": ("live-clipboard", "clipboard-history"),
    "docs/message-boards.md": ("message-boards",),
    "docs/documents.md": (
        "folio-studio", "documents", "agentic-env-folio", "rose-pine-review-comments",
        "split-tokyo-night-editor", "visual-diff-review", "kanagawa-context",
    ),
}
IMAGES = tuple(f"docs/screenshots/{name}.png" for names in GUIDES.values() for name in names)
MEDIA = (*IMAGES, f"{DEMO}.mp4", f"{DEMO}.gif")
MANIFEST = "docs/release-media.json"
README = "README.md"
CLIPBOARD = "docs/clipboard-history-verification.md"
OUTPUTS = (*MEDIA, README, CLIPBOARD, MANIFEST)


def capture(stage):
    """Use a fresh home, X server, session bus and working directory for each scene."""
    for scene in (
        "folio-studio",
        "documents",
        "agentic-env-folio",
        "split-tokyo-night-editor",
        "clipboard-history",
        "message-boards",
        "live-clipboard",
        "review",
        "demo",
    ):
        print(f"Capturing {scene}", flush=True)
        out = stage / ("docs/demo" if scene == "demo" else "docs/screenshots")
        out.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(prefix="markveil-session-") as folder:
            home = Path(folder)
            (home / "run").mkdir(mode=0o700)
            env = {
                "PATH": os.environ["PATH"],
                "HOME": folder,
                "LANG": "C.UTF-8",
                "TZ": "UTC",
                "XDG_RUNTIME_DIR": str(home / "run"),
                "GDK_BACKEND": "x11",
                "XDG_SESSION_TYPE": "x11",
                "GIO_USE_VFS": "local",
                "GDK_SCALE": "1",
                "GTK_THEME": "Adwaita",
                "LIBGL_ALWAYS_SOFTWARE": "1",
                "WEBKIT_DISABLE_COMPOSITING_MODE": "1",
                "WEBKIT_DISABLE_DMABUF_RENDERER": "1",
                "LP_NUM_THREADS": "2",
                "PYTHONPATH": os.pathsep.join(map(str, (ROOT, ROOT / "tests"))),
                "MARKVEIL_MEDIA_SESSION": "1",
            }
            subprocess.run(
                [
                    "xvfb-run",
                    "-a",
                    "-s",
                    "-screen 0 1600x1000x24 -nolisten tcp",
                    "dbus-run-session",
                    "--",
                    sys.executable,
                    "-s",
                    ROOT / "scripts/media_scenes.py",
                    scene,
                    out,
                ],
                check=True,
                cwd=home,
                env=env,
                timeout=100,
            )
    subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-nostdin",
            "-i",
            stage / f"{DEMO}.mp4",
            "-vf",
            "fps=10,split[a][b];[a]palettegen=stats_mode=full:reserve_transparent=1[p];"
            "[b][p]paletteuse=dither=bayer:bayer_scale=4:diff_mode=rectangle",
            "-loop",
            "0",
            stage / f"{DEMO}.gif",
        ],
        check=True,
        timeout=90,
    )


def version(text):
    match = re.search(r'^__version__ = "(\d+\.\d+\.\d+)"$', text, re.MULTILINE)
    if not match:
        raise ValueError("Expected a Markveil version in X.Y.Z format")
    return match[1]


def release_version():
    current = version((ROOT / "mdviewer/__init__.py").read_text())
    if f"pkgver={current}" not in (ROOT / "packaging/aur/PKGBUILD").read_text().splitlines():
        raise ValueError("PKGBUILD pkgver must match mdviewer.__version__")
    return current


def source_digest():
    # A merge or squash changes the commit ID even when the captured app is identical.
    digest = hashlib.sha256()
    for pattern in (
        "mdviewer/**/*.py",
        "assets/**/*",
        "md_viewer.py",
        "requirements.txt",
        "scripts/*media*.py",
        "tests/test_gui_smoke.py",
    ):
        for path in sorted(ROOT.glob(pattern)):
            if path.is_file():
                digest.update(str(path.relative_to(ROOT)).encode() + b"\0")
                digest.update(hashlib.sha256(path.read_bytes()).digest())
    return digest.hexdigest()


def caption(text, marker, value):
    pattern = rf"^<!-- markveil:{marker} -->\n[^\n]+$"
    result, count = re.subn(pattern, lambda _: f"<!-- markveil:{marker} -->\n{value}", text, flags=re.M)
    if count != 1:
        raise ValueError(f"Expected exactly one {marker} caption")
    return result


def check_image(body, path, document):
    if not re.search(rf'<img\b[^>]*src="{re.escape(path)}"[^>]*alt="[^"]+"', body):
        raise ValueError(f"Missing image or alt text in {document} for {path}")


def documents(current):
    readme = caption(
        (ROOT / README).read_text(),
        "demo",
        f"[Watch the {SECONDS}-second demo]({DEMO}.mp4) · Markveil v{current}",
    )
    clipboard = caption(
        (ROOT / CLIPBOARD).read_text(),
        "picker",
        f"The [v{current} picker](screenshots/clipboard-history.png) shows six types of clips "
        "with **All capture paused**. Choose **Resume all capture** to restore the previous settings "
        "for history and projects.",
    )
    for guide, names in GUIDES.items():
        body = (ROOT / guide).read_text()
        for name in names:
            check_image(body, f"screenshots/{name}.png", guide)
    check_image(readme, f"{DEMO}.gif", README)
    if f"]({DEMO}.mp4)" not in readme or f'href="{DEMO}.mp4"' not in readme:
        raise ValueError("Missing demo link in README")
    return {README: readme, CLIPBOARD: clipboard}


def verify_media(path):
    """Fully decode every file. Look for empty document panes and frozen clips."""
    video = path.suffix != ".png"
    if not 0 < path.stat().st_size <= 5 * 1024 * 1024:
        raise ValueError(f"Empty or oversized media file: {path}")
    info = json.loads(
        subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "stream=codec_name,width,height,duration",
                "-of",
                "json",
                path,
            ]
        )
    )
    (stream,) = info["streams"]
    expected = {".png": "png", ".gif": "gif", ".mp4": "h264"}[path.suffix]
    if stream["codec_name"] != expected:
        raise ValueError(f"Unexpected encoding: {path}")
    w, h = stream["width"], stream["height"]
    if video:
        if (w, h) != (1280, 800) or abs(float(stream["duration"]) - SECONDS) > 0.1:
            raise ValueError(f"Wrong recording dimensions or duration: {path}")
    elif path.stem == "clipboard-history":
        # The two-line results use a 508 × 524 client area, plus GTK chrome.
        if abs(w - 518) > 16 or abs(h - 582) > 20:
            raise ValueError("Unexpected clipboard picker dimensions")
    elif (
        abs(w - (970 if path.stem == "documents" else 1300)) > 16
        or abs(h - (726 if path.stem == "documents" else 820)) > 20
    ):
        raise ValueError(f"Unexpected window dimensions: {path}")
    filters = ("fps=1," if video else "") + "scale=160:100,format=gray"
    raw = subprocess.check_output(
        [
            "ffmpeg",
            "-v",
            "error",
            "-xerror",
            "-nostdin",
            "-i",
            path,
            "-vf",
            filters,
            "-f",
            "rawvideo",
            "-",
        ],
        timeout=45,
    )
    if len(raw) != (SECONDS if video else 1) * 16000:
        raise ValueError(f"Missing frames: {path}")
    # Ignore the title bar, sidebar and bottom strip. A pointer alone cannot pass.
    panes = [
        b"".join(raw[i + y * 160 + 45 : i + y * 160 + 145] for y in range(16, 86))
        for i in range(0, len(raw), 16000)
    ]
    if any(max(pane) - min(pane) < 30 for pane in panes):
        raise ValueError(f"Blank document pane: {path}")
    if video:
        # Note, filtered table, conversation, draft reply, posted reply, expanded activity.
        for a, b in [(0, 4), (4, 8), (8, 13), (13, 17), (17, 20)]:
            if sum(abs(x - y) > 15 for x, y in zip(panes[a], panes[b])) < 90:
                raise ValueError(f"Missing demo transition at {b}s: {path}")


def manifest(directory, current, digest):
    return {
        "version": current,
        "source_sha256": digest,
        "files": {name: hashlib.sha256((directory / name).read_bytes()).hexdigest() for name in MEDIA},
    }


class StaleMedia(ValueError):
    """The captured files or their inputs have changed."""


def check_inputs(directory):
    current = release_version()
    for name, contents in documents(current).items():
        if (directory / name).read_text() != contents:
            raise StaleMedia(f"Outdated release caption in {name}")
    recorded = json.loads((directory / MANIFEST).read_text())
    if recorded != manifest(directory, current, source_digest()):
        raise StaleMedia("Media or capture inputs changed. Run scripts/release_media.py again.")
    return current


def verify(directory):
    current = check_inputs(directory)
    for name in MEDIA:
        verify_media(directory / name)
    print(f"Verified {len(IMAGES)} screenshots, MP4, GIF and docs for v{current}")


def refresh():
    current = release_version()
    docs = documents(current)
    digest = source_digest()
    with tempfile.TemporaryDirectory(prefix="markveil-capture-") as tmp:
        stage = Path(tmp)
        capture(stage)
        for name, contents in docs.items():
            (stage / name).write_text(contents)
        (stage / MANIFEST).write_text(json.dumps(manifest(stage, current, digest), indent=2) + "\n")
        verify(stage)
        for name in OUTPUTS:
            (ROOT / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(stage / name, ROOT / name)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--check", action="store_true", help="Verify committed media without changing files"
    )
    args = parser.parse_args()
    if args.check:
        verify(ROOT)
    else:
        refresh()
