"""Find Notes ranking, original source locations and read-only folder scanning."""

import os

from mdviewer.notes_search import FILE_LIMIT, Source, find_matches, passages, scan_folders


def inbox(key, title, body, updated=0):
    return Source(("inbox", key), title, body, "Inbox", updated)


def test_ranking_recency_id_and_empty_query():
    docs = [
        inbox("d", "needlework", "needle", 5),
        inbox("c", "Needle", "needle", 3),
        inbox("b", "other", "NEEDLE", 5),
        inbox("a", "needle", "", 3),
        inbox("e", "needle", "", 4),
    ]
    assert [m.source.key[1] for m in find_matches(docs, "needle")] == list("eacdb")
    assert [m.source.key[1] for m in find_matches(docs, "")] == list("bdeac")


def test_literal_query_and_original_unicode_columns():
    line = "  Straße İß X-Request-ID 100% a_b [todo]  "
    doc = inbox("n", "summary", "one\n\n" + line + "\n")
    for query, original in [
        ("strasse", "Straße"), ("SS", "ß"), ("i\u0307ss", "İß"),
        ("X-REQUEST-ID", "X-Request-ID"), ("100%", "100%"), ("A_B", "a_b"),
        ("[todo]", "[todo]"),
    ]:
        match, = find_matches([doc], query)
        assert (match.line, match.line_number) == (line, 3)
        assert doc.body[match.start:match.end] == original
    assert not find_matches([doc], "x.request.id")


def test_live_source_shadows_saved_copy_before_matching():
    old = inbox("n", "gone", "lost needle", 15)
    live = inbox("n", "new title", "edited text", 20)
    assert not find_matches([old, live], "needle")
    assert [m.source for m in find_matches([old, live], "")] == [live]


def test_groups_count_lines_and_stream_original_unicode_offsets():
    doc = inbox("n", "Summary", "Straße\r\nOther\rStraße twice STRASSE\u2029  Straße")
    title_only = inbox("t", "Straße", "No body hit")
    title, group = find_matches([doc, title_only], "STRASSE")
    assert title.count == 0 and not list(passages(title, "strasse"))
    assert group.count == 3 and group.line_number == 1
    lines = list(passages(group, "strasse"))
    assert [m.line_number for m in lines] == [1, 3, 4]
    assert [doc.body[m.start:m.end] for m in lines] == ["Straße"] * 3
    preview, = find_matches([doc], "")
    assert not preview.count and not list(passages(preview, ""))


def test_dense_search_can_be_cancelled_inside_a_single_document():
    doc = inbox("n", "Summary", "x\n" * (FILE_LIMIT // 2))
    calls = 0

    def cancelled():
        nonlocal calls
        calls += 1
        return calls >= 3

    assert find_matches([doc], "x", cancelled) == []
    assert 3 <= calls <= 5


def test_recursive_scanning_is_bounded_and_follows_no_links(tmp_path):
    root = tmp_path / "selected"
    child = root / "inner"
    child.mkdir(parents=True)
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "private.md").write_text("outside")
    (root / ".hidden").mkdir()
    (root / ".hidden" / "hidden.md").write_text("hidden")
    (root / "symdir").symlink_to(outside, target_is_directory=True)
    (root / "symlink.txt").symlink_to(outside / "private.md")
    (root / "binary.md").write_bytes(b"hello\x00world")
    (root / "encoding.txt").write_bytes(b"\xffbad")
    (root / "large.txt").write_bytes(b"A" * (FILE_LIMIT + 1))
    os.mkfifo(root / "pipe.md")
    (root / "unrelated.py").write_text("ignored")
    file = child / "note.TXT"
    file.write_text("  Original\nlast")
    stamp = (file.stat().st_ino, file.stat().st_mtime_ns)
    docs, skipped = scan_folders([root, child])
    assert len(docs) == 1
    assert (docs[0].key, docs[0].label, docs[0].body) == (
        ("file", str(file)), "inner", "  Original\nlast"
    )
    assert skipped >= 7
    assert stamp == (file.stat().st_ino, file.stat().st_mtime_ns)
    file.rename(root / "renamed.md")
    assert [doc.title for doc in scan_folders([root])[0]] == ["renamed.md"]
    (root / "renamed.md").unlink()
    assert not scan_folders([root])[0]
