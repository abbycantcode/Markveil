"""Regression tests for snapshots written by multiple Markveil windows."""

from mdviewer.session import SessionSnapshot, SessionStore, TabSnapshot


def test_session_replacement_preserves_snapshots_from_other_windows(monkeypatch, tmp_path):
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path))
    first = SessionSnapshot([TabSnapshot("First.md", text="draft", dirty=True)], 0)
    second = SessionSnapshot([TabSnapshot("Second.md", text="another draft", dirty=True)], 0)
    updated = SessionSnapshot([TabSnapshot("First.md", text="edited draft", dirty=True)], 0)
    SessionStore().save(first)

    primary = SessionStore()
    concurrent = SessionStore()
    try:
        assert primary.restore() == [first]
        assert concurrent.restore() == []
        concurrent.save(second)
        primary.save(updated)
    finally:
        primary.close()
        concurrent.close()

    restarted = SessionStore()
    try:
        assert restarted.restore() == [second, updated]
    finally:
        restarted.close()
