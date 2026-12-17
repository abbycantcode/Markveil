"""Plan release jobs and stage reviewable changes without any GitHub credentials."""

import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

from scripts import release_media as media


def plan(event, current, previous, requested, ref, tooling_changed):
    if event == "workflow_dispatch":
        if not requested:
            return "preview"
        if requested != current or ref != "refs/heads/main":
            raise ValueError("Retry requires the exact version currently on main")
        return "publish"
    if event not in ("pull_request", "push"):
        raise ValueError(f"Unexpected event {event}")
    if current == previous:
        return "preview" if tooling_changed and event == "pull_request" else "skip"
    if tuple(map(int, current.split("."))) <= tuple(map(int, previous.split("."))):
        raise ValueError("Release version must increase")
    if event == "pull_request":
        return "prepare"
    if ref != "refs/heads/main":
        raise ValueError("Publish only from main")
    return "publish"


def git(*args):
    return subprocess.check_output(["git", *args])


def choose():
    current = media.release_version()
    base = os.environ["BASE_SHA"] or "HEAD"
    prev = media.version(git("show", f"{base}:mdviewer/__init__.py").decode())
    changed = git(
        "diff",
        "--name-only",
        base,
        "HEAD",
        "--",
        "scripts",
        ".github/workflows",
        "packaging/aur",
        "tests/test_release_media.py",
    )
    mode = plan(
        os.environ["GITHUB_EVENT_NAME"],
        current,
        prev,
        os.environ.get("REQUESTED", ""),
        os.environ["GITHUB_REF"],
        bool(changed),
    )
    print(f"version={current}")
    print(f"mode={mode}")


def up_to_date():
    current = media.release_version()
    try:
        record = json.loads((media.ROOT / media.MANIFEST).read_text())
        return record == media.manifest(media.ROOT, current, media.source_digest()) and all(
            (media.ROOT / name).read_text() == value for name, value in media.documents(current).items()
        )
    except (FileNotFoundError, json.JSONDecodeError):
        return False


def prepare(mode):
    if mode == "publish":
        # Never generate files in the publishing checkout. The tag must contain them already.
        media.verify(media.ROOT)
        return
    if mode not in ("preview", "prepare"):
        raise ValueError(mode)
    preview = Path("build/release-preview")
    base = os.environ.get("BASE_SHA") or "HEAD"
    previous = set(git("ls-tree", "-r", "--name-only", base).decode().splitlines())
    for name in media.OUTPUTS:
        if name in previous:
            before = preview / "before" / name
            before.parent.mkdir(parents=True, exist_ok=True)
            before.write_bytes(git("show", f"{base}:{name}"))

    # A push by the bot must converge, even when video timestamps differ across captures.
    if mode == "preview" or not up_to_date():
        media.refresh()
    media.verify(media.ROOT)
    for name in media.OUTPUTS:
        after = preview / "after" / name
        after.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(name, after)
    git("add", "--", *media.OUTPUTS)
    patch = git("diff", "--cached", "--binary", "--", *media.OUTPUTS)
    (preview / "media.patch").write_bytes(patch)
    with open(os.environ["GITHUB_OUTPUT"], "a") as output:
        print(f"changed={str(bool(patch)).lower()}", file=output)


if __name__ == "__main__":
    if sys.argv[1] == "plan":
        choose()
    else:
        prepare(sys.argv[1])
