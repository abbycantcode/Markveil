"""Keep test notes, boards and preferences out of the desktop session."""

import pytest


@pytest.fixture(autouse=True)
def private_markveil_storage(tmp_path_factory, monkeypatch):
    # Some GUI scenarios create real Inbox notes through a default NoteStore.
    # Isolate these before application construction, also for child processes.
    root = tmp_path_factory.mktemp("markveil-xdg")
    for name in ("data", "state", "config", "cache"):
        monkeypatch.setenv(f"XDG_{name.upper()}_HOME", str(root / name))
