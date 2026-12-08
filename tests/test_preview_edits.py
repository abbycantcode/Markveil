import pytest

from mdviewer.markdown_engine import render_document
from mdviewer.preview_edits import ParagraphPreview


@pytest.mark.parametrize("hard_breaks", [False, True])
def test_successive_paragraph_edits_match_complete_render(hard_breaks):
    heading = "## Résumé"
    blocks = [heading, "First **paragraph**.", heading, "Same text.", "Same text."]

    def render(source):
        return render_document(source, theme="paper", hard_breaks=hard_breaks,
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
        edit = preview.update(source, previous, theme="paper", hard_breaks=hard_breaks)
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
