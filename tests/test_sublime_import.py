"""Workspace parsing against a reduced disposable Sublime Text build 4215 fixture."""

from hashlib import sha256
import builtins
import io
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


FIXTURE = Path(__file__).parent / "fixtures" / "sublime-4215.sublime-workspace"


def test_parse_workspace_without_opening_referenced_files(tmp_path, monkeypatch):
    from mdviewer.sublime_import import load_workspace

    path = tmp_path / "Field notes.sublime-workspace"
    original = FIXTURE.read_bytes()
    path.write_bytes(original)
    (tmp_path / "saved.txt").write_text("Saved on disk, only.\n")
    (tmp_path / "edited.txt").write_text("Original disk text.\n")
    alias = tmp_path / "Alias.sublime-workspace"
    alias.symlink_to(path)

    def guard_open(opener):
        def guarded(target, *args, **kwargs):
            if not isinstance(target, int):
                assert Path(target).resolve() == path
            return opener(target, *args, **kwargs)

        return guarded

    with monkeypatch.context() as guarded:
        guarded.setattr(os, "open", guard_open(os.open))
        guarded.setattr(builtins, "open", guard_open(builtins.open))
        guarded.setattr(io, "open", guard_open(io.open))
        workspace = load_workspace(alias)

    assert path.read_bytes() == original
    assert workspace.identity == str(path)
    saved, edited, unnamed = workspace.buffers
    assert saved.title == saved.path == "saved.txt"
    assert (saved.body, saved.size, saved.digest) == (None, 22, "")
    assert edited.title == edited.path == "edited.txt"
    assert edited.body == "Original disk text.\nThese edits exist in the workspace only.\n"
    assert edited.size == len(edited.body.encode("utf-8"))
    assert edited.digest == sha256(edited.body.encode("utf-8")).hexdigest()
    assert unnamed.path is None
    assert unnamed.title == "Unfiled field observation."
    assert unnamed.body == "Unfiled field observation.\nSecond line.\n"


@pytest.fixture
def workspace(tmp_path):
    path = tmp_path / "Synthetic.sublime-workspace"
    document = json.loads(FIXTURE.read_bytes())

    def write():
        path.write_text(json.dumps(document), encoding="utf-8")
        return path

    return document, write


def test_equal_buffers_remain_distinct_across_reloads_and_revisions(workspace):
    from mdviewer.sublime_import import load_workspace

    document, write = workspace
    buffers = document["buffers"]
    sheets = document["groups"][0]["sheets"]
    buffers[-1]["contents"] = "Unfiled café 🔬 field observation.\nSecond line.\n"
    buffers[-1]["settings"]["buffer_size"] = 47
    duplicate = json.loads(json.dumps(buffers[-1]))
    del buffers[-1]["settings"]["name"]
    buffers.append(duplicate)
    sheets.append({"buffer": 3, "type": "text"})
    path = write()
    initial = load_workspace(path)
    first, second = initial.buffers[-2:]
    assert first.body == second.body
    assert first.digest == second.digest
    assert first.identity != second.identity
    assert first.title == "Untitled buffer 3"
    assert first.size == second.size == 51
    assert load_workspace(path) == initial

    duplicate["contents"] = "  東京\n"
    revised = load_workspace(write())
    updated = revised.buffers[-1]
    assert revised.identity == initial.identity
    assert revised.buffers[:-1] == initial.buffers[:-1]
    assert updated.body == "  東京\n"
    assert updated.size == len(updated.body.encode("utf-8"))
    assert updated.identity == second.identity
    assert updated.digest != second.digest


def test_named_identity_survives_changes_to_buffer_order(workspace):
    from mdviewer.sublime_import import load_workspace

    document, write = workspace
    initial = load_workspace(write())
    buffers = document["buffers"]
    buffers[0], buffers[1] = buffers[1], buffers[0]
    for sheet in document["groups"][0]["sheets"][:2]:
        sheet["buffer"] = 1 - sheet["buffer"]
    reordered = load_workspace(write())
    assert {item.path: item.identity for item in initial.buffers[:2]} == {
        item.path: item.identity for item in reordered.buffers[:2]
    }


@pytest.mark.parametrize(
    ("content", "message"),
    [
        (b"{", "JSON"),
        (b'{"buffers": []}', "shape"),
        (b"\xff", "UTF-8"),
        (b'{"buffers": NaN, "groups": []}', "JSON"),
        pytest.param(b"[" * 2_000 + b"]" * 2_000, "nested|shape", id="deeply-nested"),
        pytest.param(b"9" * 5_000, "JSON", id="huge-integer"),
    ],
)
def test_invalid_workspace_file_is_rejected(tmp_path, content, message):
    from mdviewer.sublime_import import load_workspace

    path = tmp_path / "Invalid.sublime-workspace"
    path.write_bytes(content)
    with pytest.raises(ValueError, match=message):
        load_workspace(path)


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("file_size", True, "file_size"),
        ("file_size", -1, "file_size"),
        ("file_size", 1.5, "file_size"),
        ("file_size", 2**63, "file_size"),
        ("settings", {"buffer_size": True}, "buffer_size"),
        ("settings", {"name": "\ud800"}, "Unicode"),
        ("file", "\ud800", "Unicode"),
        ("file", "has\0nul.txt", "NUL"),
        ("contents", "\udfff", "Unicode"),
        ("contents", "has\0nul", "NUL"),
        ("contents", None, "contents"),
    ],
)
def test_invalid_buffer_field_is_rejected(workspace, field, value, message):
    from mdviewer.sublime_import import load_workspace

    document, write = workspace
    document["buffers"][0][field] = value
    with pytest.raises(ValueError, match=message):
        load_workspace(write())


@pytest.mark.parametrize(
    ("field", "value", "message"),
    [
        ("buffer", True, "buffer"),
        ("buffer", -1, "buffer"),
        ("buffer", 3, "buffer"),
        ("type", "image", "text sheet"),
        ("file", "other.txt", "file"),
    ],
)
def test_unsupported_sheet_is_rejected(workspace, field, value, message):
    from mdviewer.sublime_import import load_workspace

    document, write = workspace
    document["groups"][0]["sheets"][0][field] = value
    with pytest.raises(ValueError, match=message):
        load_workspace(write())


def test_oversized_workspace_is_rejected_before_parsing(tmp_path, monkeypatch):
    from mdviewer import sublime_import

    path = tmp_path / "Large.sublime-workspace"
    path.write_bytes(b"x" * 33)
    monkeypatch.setattr(sublime_import, "MAX_WORKSPACE_BYTES", 32)
    with pytest.raises(ValueError, match="size limit"):
        sublime_import.load_workspace(path)


def test_workspace_with_too_many_preview_rows_is_rejected(workspace, monkeypatch):
    from mdviewer import sublime_import

    _, write = workspace
    monkeypatch.setattr(sublime_import, "MAX_WORKSPACE_BUFFERS", 2)
    with pytest.raises(ValueError, match="buffer limit"):
        sublime_import.load_workspace(write())


def test_fifo_is_rejected_without_waiting_for_a_writer(tmp_path):
    path = tmp_path / "Fifo.sublime-workspace"
    os.mkfifo(path)
    result = subprocess.run(
        [
            sys.executable,
            "-c",
            "from mdviewer.sublime_import import load_workspace\n"
            "import sys\n"
            "try:\n"
            "    load_workspace(sys.argv[1])\n"
            "except (ValueError, OSError) as error:\n"
            "    sys.exit(str(error))\n",
            str(path),
        ],
        capture_output=True,
        text=True,
        timeout=3,
    )
    assert result.returncode == 1
    assert "regular file" in result.stderr
