"""Review state, quote identity and backwards compatibility."""

import json

import pytest

from mdviewer.review_comments import ReviewSession, export_markdown, load_review_markdown, locate_quote
from mdviewer.session import SessionSnapshot, TabSnapshot


def test_resolved_status_survives_sidecar_and_session(tmp_path):
    review = ReviewSession()
    first = review.add("Notes", "Keep", "Done\n\n## Details", line=3)
    second = review.add("Notes", "Keep", "**Status: Resolved**", line=10)
    review.mark_exported()
    review.update(first.id, resolved=False)
    assert not review.has_unexported_changes
    review.update(first.id, resolved=True)
    assert review.has_unexported_changes and not second.resolved
    sidecar = tmp_path / "Notes.review.md"
    sidecar.write_text(export_markdown("Notes.md", review.list()))
    loaded = load_review_markdown(sidecar)
    assert loaded == review.list()
    state = SessionSnapshot([TabSnapshot("Notes", comments=loaded, comments_dirty=True)], 0)
    assert SessionSnapshot.from_json(state.to_json()) == state
    legacy = json.loads(state.to_json())
    comment = legacy["tabs"][0]["comments"][0]
    del comment["resolved"]
    assert not SessionSnapshot.from_json(json.dumps(legacy)).tabs[0].comments[0].resolved
    comment["resolved"] = "false"
    with pytest.raises(ValueError):
        SessionSnapshot.from_json(json.dumps(legacy))
    review.update(first.id, resolved=False)
    sidecar.write_text(export_markdown("Notes.md", review.list()))
    assert load_review_markdown(sidecar) == review.list()


def test_quote_match_is_exact_and_unique():
    assert locate_quote("α\n\n移動\nNext", "移動\nNext") == 3
    assert locate_quote("same\nsame", "same") is None
    assert locate_quote("aaaa", "aaa") is None
    assert locate_quote("123", "") is None
    assert locate_quote("Moved", "moved") is None
