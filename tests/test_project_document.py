from __future__ import annotations

import io

import pytest

from mdviewer.cli import parse_args

TOKEN = "bfb4973ced4d8cbc90315b33e306de15"


def test_studio_project_launch_requires_only_the_ephemeral_token():
    class UnreadableInput(io.StringIO):
        def read(self, *args):
            raise AssertionError("project launch must not consume piped stdin")

    options = parse_args(["--clipboard-project", TOKEN], stdin_stream=UnreadableInput())
    assert options.clipboard_project == TOKEN
    assert options.stdin_text is None
    assert options.mode == "preview" and not options.readonly


@pytest.mark.parametrize("args", [
    ["short"], [TOKEN, "note.md"], [TOKEN, "-"], [TOKEN, "--readonly"],
    [TOKEN, "--edit"], [TOKEN, "--diff", "a.md", "b.md"],
])
def test_studio_project_launch_rejects_incompatible_arguments(args):
    with pytest.raises(SystemExit) as error:
        parse_args(["--clipboard-project", *args])
    assert error.value.code == 2


def test_project_dock_install_leaves_history_capture_opt_in(monkeypatch):
    from mdviewer.cli import main

    pytest.importorskip("gi")
    calls = []
    monkeypatch.setattr(
        "mdviewer.history_gnome_setup.install_gnome_clipboard",
        lambda **options: calls.append(options),
    )
    assert main(["markveil", "--install-project-dock"]) == 0
    assert calls == [{"projects_only": True}]
