import pytest

from mdviewer.markdown_engine import render_document, restyle_preview
from mdviewer.preview_edits import ParagraphPreview


def test_palette_change_and_next_paragraph_edit_match_a_fresh_page():
    source = "# Guide\n\nOriginal text."
    custom = 'p { letter-spacing: 0.1em; } /* </style> */'
    settings = dict(allow_remote_images=False, custom_css=custom, vim_enabled=False,
                    initial_scroll_ratio=.3)
    initial = render_document(source, theme="folio", **settings)
    preview = ParagraphPreview.from_render(source, initial)
    assert preview is not None
    updated = restyle_preview(initial, "nord", **settings)
    assert updated.nonce == initial.nonce and updated.body_markup == initial.body_markup
    assert updated.html.count("letter-spacing: 0.1em;") == 1
    assert "/* </style> */" not in updated.html
    source += " Added a **link**."
    edit = preview.update(source, updated, theme="nord", hard_breaks=False)
    assert edit is not None
    fresh = render_document(source, theme="nord", **settings)
    assert edit.result.html.replace(edit.result.nonce, fresh.nonce) == fresh.html


@pytest.mark.parametrize("hard_breaks", [False, True])
def test_successive_paragraph_edits_match_complete_render(hard_breaks):
    heading = "## Résumé"
    blocks = [heading, "First **paragraph**.", heading, "Same text.", "Same text."]

    def render(source):
        return render_document(source, theme="nord", hard_breaks=hard_breaks,
                               literal_domain_wildcards=hard_breaks)

    initial = "\n\n".join(blocks)
    previous = render(initial)
    preview = ParagraphPreview.from_render(initial, previous)
    assert preview is not None
    for revision, updated in enumerate([
        [heading, "First **edit**.\nSee `code`.", *blocks[2:]],
        [heading, "First **edit**.\nSee `code`.", "New [link](./guide.md).", *blocks[2:]],
        [heading, *blocks[2:]],
        [heading, *blocks[2:], "Added at the end."],
    ], 1):
        source = "\n\n\n".join(updated) + "\n"
        edit = preview.update(source, previous, theme="nord", hard_breaks=hard_breaks)
        assert edit is not None
        complete = render(source)
        assert edit.result.body_markup == complete.body_markup
        assert edit.result.nonce != previous.nonce
        assert f"'nonce-{edit.result.nonce}'" in edit.result.html
        assert f'<script nonce="{edit.result.nonce}">' in edit.result.html
        assert previous.nonce not in edit.result.html
        assert edit.result.headings == complete.headings
        assert edit.result.vendor_assets == complete.vendor_assets
        assert preview.revision == revision
        previous = edit.result


@pytest.mark.parametrize("change", [
    "## Renamed", "New $x$ math", "See ![image](https://example.org/a.png)",
    "See [^note]", "[x]: /target", "<details>Text</details>", "- [ ] task",
    "A title\n====", "A\n|b|", "~~~\ncode\n~~~", "An &amp; entity",
])
def test_structure_changes_fall_back_without_advancing_revision(change):
    source = "# Guide\n\nOriginal."
    result = render_document(source)
    preview = ParagraphPreview.from_render(source, result)
    assert preview is not None
    modified = "# Guide\n\n" + change
    assert preview.update(modified, result, theme="folio", hard_breaks=False) is None
    assert preview.revision == 0
    assert preview.blocks == ["# Guide", "Original."]


def test_reference_definitions_require_document_context():
    source = "# Guide\n\nSee [the guide][x].\n\n[x]: /target"
    complete = render_document(source)
    assert 'href="/target"' in complete.body_markup
    assert ParagraphPreview.from_render(source, complete) is None


@pytest.mark.parametrize("hard_breaks", [False, True])
def test_typing_reuses_headings_until_paragraph_lines_or_gaps_move_them(hard_breaks):
    def render(source):
        return render_document(source, theme="folio", hard_breaks=hard_breaks,
                               literal_domain_wildcards=hard_breaks)

    original = "# Notes\n\nFirst.\n\n## More\n\nLast."
    previous = render(original)
    preview = ParagraphPreview.from_render(original, previous)
    assert preview is not None
    for index, source in enumerate((
        original.replace("First.", "First **résumé** and `code`."),
        original.replace("First.", "See [guide](./guide.md)."),
        original.replace("First.", "Two lines.\nAnother *.example.org"),
        original.replace("First.", "Separated.\n"),
        "\n" + original,
        original,
    )):
        edit = preview.update(source, previous, theme="folio", hard_breaks=hard_breaks)
        assert edit is not None
        if index < 2:
            assert edit.result.headings is previous.headings
        expected = render(source)
        assert edit.result.headings == expected.headings
        assert edit.result.body_markup == expected.body_markup
        previous = edit.result


def test_local_edits_skip_building_a_second_page(monkeypatch):
    from mdviewer import markdown_engine

    source = "# Notes\n\nInitial."
    result = render_document(source)
    preview = ParagraphPreview.from_render(source, result)
    assert preview is not None
    monkeypatch.setattr(markdown_engine, "get_client_js", lambda **_: pytest.fail("rebuilt page script"))
    edit = preview.update(source + " New **text**.", result, theme="folio", hard_breaks=False)
    assert edit is not None
    assert edit.fragments == ["<p>Initial. New <strong>text</strong>.</p>"]
    assert preview.update(source + " katex", edit.result, theme="folio", hard_breaks=False) is None


@pytest.mark.parametrize("separator", ["\u0085", "\u2028", "\u2029"])
def test_unicode_line_separator_requires_full_heading_scan(separator):
    source = "# Guide\n\nAlpha"
    updated = source + separator + "## New"
    result = render_document(source)
    preview = ParagraphPreview.from_render(source, result)
    assert preview is not None
    assert preview.update(updated, result, theme="folio", hard_breaks=False) is None
    complete = render_document(updated)
    assert complete.headings[-1].text == "New"
    assert ParagraphPreview.from_render(updated, complete) is None
