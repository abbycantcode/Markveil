"""Preview text must match the Markdown delivered to a batch destination."""

import pytest

from mdviewer.clip_batch import format_clips


@pytest.mark.parametrize(("style", "expected"), [
    ("plain", "α\r\n  next\n\n😀\n"),
    ("sections", "α\r\n  next\n\n---\n\n😀\n"),
    ("bullets", "- α\n    next\n- 😀\n  "),
    ("numbered", "1. α\n     next\n2. 😀\n   "),
    ("quotes", "> α\n>   next\n\n> 😀\n> "),
])
def test_multiline_clip_formats(style, expected):
    assert format_clips(["α\r\n  next", "😀\n"], style) == expected


def test_metadata_is_optional_and_never_inferred_from_text():
    assert format_clips(["  https://example.org/\n "]) == "  https://example.org/\n "
    assert format_clips(["first", "second"], title="Report [1]", url="https://example.org/r(1)",
                        annotation="Review") == (
        "first\n\nsecond\n\nSource: [Report \\[1\\]](https://example.org/r%281%29)\n\n**Annotation**\n\nReview"
    )
    assert format_clips(["a"], url="https://example.org").endswith("Source: <https://example.org>")
    assert format_clips(["a"], title="Report").endswith("Source: Report")


@pytest.mark.parametrize("url", ["file:///tmp/note", "https://", "https://[", "javascript:alert(1)",
                                 "https://two words", "https://x\ny", "https://host:bad", "//host"])
def test_only_accept_explicit_http_links(url):
    with pytest.raises(ValueError, match="HTTP"):
        format_clips(["a"], url=url)
