"""Release gates, capture failure isolation, and publishing against a local remote."""

import hashlib
import os
import subprocess

import pytest

from scripts import release_ci as ci, release_media as media

MAIN = "refs/heads/main"


def test_release_triggers():
    assert ci.plan("pull_request", "2.4.0", "2.3.0", "", "refs/pull/1/merge", False) == "prepare"
    assert ci.plan("push", "2.4.0", "2.3.0", "", MAIN, False) == "publish"
    assert ci.plan("pull_request", "2.3.0", "2.3.0", "", "", True) == "preview"
    assert ci.plan("push", "2.3.0", "2.3.0", "", MAIN, True) == "skip"
    assert ci.plan("workflow_dispatch", "2.3.0", "", "", MAIN, False) == "preview"
    assert ci.plan("workflow_dispatch", "2.3.0", "", "2.3.0", MAIN, False) == "publish"
    for event, previous, requested, ref in [
        ("push", "2.10.0", "", MAIN),
        ("push", "2.2.0", "", "refs/heads/other"),
        ("workflow_dispatch", "", "2.3.0", "refs/heads/other"),
        ("workflow_dispatch", "", "2.4.0", MAIN),
    ]:
        with pytest.raises(ValueError):
            ci.plan(event, "2.3.0", previous, requested, ref, False)


@pytest.fixture
def candidate(tmp_path, monkeypatch):
    for name in [media.README, media.CLIPBOARD, *media.GUIDES, *media.MEDIA]:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_bytes(b"old media" if name in media.MEDIA else (media.ROOT / name).read_bytes())
    for name, text in [
        ("mdviewer/__init__.py", '__version__ = "9.8.7"'),
        ("packaging/aur/PKGBUILD", "pkgver=9.8.7"),
    ]:
        path = tmp_path / name
        path.parent.mkdir(exist_ok=True, parents=True)
        path.write_text(text)
    monkeypatch.setattr(media, "ROOT", tmp_path)

    def fake_capture(stage):
        for name in media.MEDIA:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            (stage / name).write_bytes(name.encode())

    monkeypatch.setattr(media, "capture", fake_capture)
    monkeypatch.setattr(media, "verify_media", lambda path: None)
    return tmp_path


def test_refresh_updates_only_marked_captions_and_converges(candidate):
    assert not ci.up_to_date()
    old = (candidate / media.CLIPBOARD).read_text()
    media.refresh()
    assert ci.up_to_date()
    for name in (media.CLIPBOARD, media.README):
        assert "v9.8.7" in (candidate / name).read_text()
    assert (candidate / media.CLIPBOARD).read_text().split("## Desktop test history")[1] == old.split(
        "## Desktop test history"
    )[1]
    ci.prepare("publish")
    (candidate / "mdviewer/themes.py").write_text("# changed theme")
    assert not ci.up_to_date()
    with pytest.raises(ValueError, match="capture inputs"):
        ci.prepare("publish")


def test_corrupt_asset_invalidates_the_set(candidate):
    media.refresh()
    (candidate / media.MEDIA[-1]).write_bytes(b"bad gif")
    assert not ci.up_to_date()
    with pytest.raises(ValueError, match="Media"):
        ci.prepare("publish")


def test_missing_screenshot_can_be_regenerated(candidate):
    media.refresh()
    missing = candidate / media.IMAGES[0]
    missing.unlink()
    assert not ci.up_to_date()
    media.refresh()
    assert missing.is_file() and ci.up_to_date()


@pytest.mark.parametrize("guide", media.GUIDES)
def test_missing_guide_screenshot_stops_generation(candidate, guide):
    path = candidate / guide
    image = media.GUIDES[guide][0]
    path.write_text(path.read_text().replace(f"screenshots/{image}.png", "missing.png"))
    with pytest.raises(ValueError, match="Missing"):
        media.refresh()


@pytest.mark.parametrize("name", [media.MEDIA[-1], media.MEDIA[-2]])
def test_missing_readme_reference_stops_generation(candidate, name):
    readme = candidate / media.README
    readme.write_text(readme.read_text().replace(name, "old-path"))
    with pytest.raises(ValueError, match="Missing"):
        media.refresh()


def test_failed_verification_leaves_existing_files_untouched(candidate, monkeypatch):
    before = {name: (candidate / name).read_bytes() for name in media.OUTPUTS if name != media.MANIFEST}

    def reject_last_file(path):
        if path.suffix == ".gif":
            raise ValueError("Bad recording")

    monkeypatch.setattr(media, "verify_media", reject_last_file)
    with pytest.raises(ValueError, match="Bad recording"):
        media.refresh()
    for name, expected in before.items():
        assert (candidate / name).read_bytes() == expected
    assert not (candidate / media.MANIFEST).exists()


def test_release_rejects_mismatch_or_duplicate_caption(candidate):
    (candidate / "packaging/aur/PKGBUILD").write_text("pkgver=2.0.0")
    with pytest.raises(ValueError, match="pkgver"):
        media.refresh()
    with pytest.raises(ValueError, match="exactly one"):
        media.caption("<!-- markveil:demo -->\none\n" * 2, "demo", "new")


def test_publish_checks_assets_and_main_before_tagging(tmp_path, monkeypatch):
    """Run the real publish script against a private local Git remote and a stand-in for gh."""
    monkeypatch.chdir(tmp_path)
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("PATH", str(tmp_path) + os.pathsep + os.environ["PATH"])
    monkeypatch.setenv("GITHUB_REF", MAIN)
    gh = tmp_path / "gh"
    gh.write_text('#!/bin/bash\necho "$@" > "$HOME/upload"\n')
    gh.chmod(0o755)

    def git(*args):
        return subprocess.check_output(["git", *args], text=True).strip()

    git("init", "-q", "-b", "main")
    git("config", "user.name", "Local CI test")
    git("config", "user.email", "ci@example.invalid")
    git("commit", "--allow-empty", "-qm", "release")
    git("init", "--bare", "-q", "remote.git")
    git("remote", "add", "origin", str(tmp_path / "remote.git"))
    git("push", "-q", "origin", "main")
    sha = git("rev-parse", "HEAD")
    monkeypatch.setenv("GITHUB_SHA", sha)
    package = tmp_path / "build/package/markveil-1.2.3-1-any.pkg.tar.zst"
    package.parent.mkdir(parents=True)
    package.write_bytes(b"demo")
    sums = package.with_name("SHA256SUMS")
    sums.write_text("invalid")
    cmd = ["bash", media.ROOT / "scripts/publish-release.sh", "1.2.3"]
    assert subprocess.run(cmd).returncode != 0
    assert not git("tag") and not (tmp_path / "upload").exists()
    sums.write_text(f"{hashlib.sha256(package.read_bytes()).hexdigest()}  {package.name}\n")
    subprocess.run(cmd, check=True)
    assert git("rev-parse", "v1.2.3^{commit}") == sha
    assert "release create v1.2.3 --verify-tag" in (tmp_path / "upload").read_text()
    (tmp_path / "upload").unlink()
    git("commit", "--allow-empty", "-qm", "later")
    monkeypatch.setenv("GITHUB_SHA", git("rev-parse", "HEAD"))
    assert subprocess.run(cmd).returncode != 0  # Local HEAD is ahead of the remote.
    git("push", "-q", "origin", "main")
    assert subprocess.run(cmd).returncode != 0  # The tag still belongs to the previous release.
    assert git("rev-parse", "v1.2.3^{commit}") == sha
    assert not (tmp_path / "upload").exists()
