from mdviewer.history import History, HistoryLimits, HistoryPreferences, payload_size
from mdviewer.search_text import match_ranges


def test_highlights_use_original_offsets_and_limit_nonoverlapping_matches():
    text = "👋 Straße <strasse> ß"
    assert [text[i:j] for i, j in match_ranges(text, "STRASSE")] == ["Straße", "strasse"]
    assert list(match_ranges("ßß", "s")) == [(0, 1), (1, 2)]
    assert list(match_ranges("ßÀßÀ", "sÀ")) == [(0, 2), (2, 4)]
    assert list(match_ranges("x" * 1000, "xx", limit=2)) == [(0, 2), (2, 4)]
    assert not list(match_ranges("text", ""))


def test_exact_fidelity_and_search_past_preview():
    history = History()
    original = " \t" + "x" * 240 + "\r\nStraße e\u0301\u202e 👋\n"
    entry = history.add(original)
    assert history.search("STRASSE")[0].text == original
    assert history.search("STRASSE.")[0:] == []
    assert history.search("e\u0301") == [entry]
    assert "Straße" not in entry.preview
    assert "\u202e" not in history.add("a\u202eb").preview
    assert history.add(" \t\n") is None
    assert history.add("bad\0text") is None
    assert payload_size("\ud800") is None


def test_deduplication_and_immediate_limits():
    history = History(HistoryLimits(3, 2))
    small = "exact\t\n"
    original = history.add("one")
    history.add(small)
    history.add("Ω" * 1024)
    assert history.add("one") is original
    history.add("two")
    assert [entry.text for entry in history.entries] == ["two", "one", "Ω" * 1024]
    history.set_limits(HistoryLimits(1, 1))
    assert [entry.text for entry in history.entries] == ["two"]
    history.remove(history.entries[0])
    assert history.entries == []


def test_default_count_and_byte_edges():
    history = History()
    for i in range(100):
        history.add(f"value {i}")
    history.add("value 0")
    history.add("newest")
    assert len(history.entries) == 100
    assert history.entries[1].text == "value 0"
    assert history.search("value 1")[-1].text == "value 10"
    for n in (65535, 65536, 65537):
        entry = history.add("a" * (n - 3) + "€")
        assert (entry is not None) == (n <= 65536)


def test_aggregate_quota_and_invalid_settings():
    import pytest

    history = History(HistoryLimits(1000, 1024))
    for i in range(17):
        history.add(chr(65 + i) * 1048576)
    assert len(history.entries) == 16
    assert history.entries[-1].text[0] == "B"
    for invalid in (True, 0, 1001, 1.5):
        with pytest.raises(ValueError, match="count"):
            HistoryLimits(invalid, 64)
    assert history.limits == HistoryLimits(1000, 1024)
    history.clear()
    assert history.entries == []


def test_preferences_contain_limits_only(tmp_path, monkeypatch):
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path))
    from mdviewer.history import load_preferences, save_limits, set_autostart

    assert load_preferences() == HistoryPreferences()
    value = HistoryPreferences(True, HistoryLimits(9, 4))
    set_autostart(True)
    save_limits(value.limits)
    assert load_preferences() == value
    path = tmp_path / "markveil" / "clipboard-history.json"
    assert path.stat().st_mode & 0o777 == 0o600
    path.write_text('{"enabled":true,"count":0,"size_kib":9}')
    assert load_preferences() == HistoryPreferences(True)
    set_autostart(False)
    save_limits(value.limits)
    assert not load_preferences().enabled


def test_application_id_isolates_session_and_seat(monkeypatch):
    from mdviewer.history import picker_id

    monkeypatch.delenv("WAYLAND_DISPLAY", raising=False)
    monkeypatch.setenv("XDG_SESSION_ID", "1")
    monkeypatch.setenv("DISPLAY", ":23.0")
    first = picker_id()
    monkeypatch.setenv("DISPLAY", ":23")
    assert picker_id() == first
    monkeypatch.setenv("XDG_SEAT", "seat1")
    assert picker_id() != first
    second = picker_id()
    monkeypatch.delenv("XDG_SESSION_ID")
    assert picker_id() == second
    monkeypatch.setenv("DISPLAY", ":24")
    assert picker_id() != second


def test_history_command_does_not_read_piped_document():
    from io import StringIO
    from mdviewer.cli import parse_args

    stream = StringIO("piped text")
    options = parse_args(["--clipboard-history"], stdin_stream=stream)
    assert options.clipboard_history and options.stdin_text is None
    assert stream.tell() == 0


def test_draft_command_preserves_line_endings():
    from io import BytesIO, TextIOWrapper
    from mdviewer.cli import parse_args

    body = " \tfoo\r\nβ\n"
    with TextIOWrapper(BytesIO(body.encode("utf-8")), encoding="utf-8") as stream:
        options = parse_args(["--clipboard-history-draft"], stdin_stream=stream)
    assert options.clipboard_history_draft
    assert options.stdin_text == body
