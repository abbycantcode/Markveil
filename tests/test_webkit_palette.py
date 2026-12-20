"""Contrast regression checks against the actual WebKit document rendering."""

from __future__ import annotations

import json
import time

import pytest

from mdviewer.themes import THEME_ORDER

_SAMPLE = """# Field notes

Plain body text with a [readable link](https://example.org), **strong text**,
`inline code`, <mark>highlighted text</mark>, and a footnote.[^1]

> A blockquote with a [link](https://example.org).

| Column | Value |
| --- | --- |
| Name | A value |

> [!NOTE]
> Note body.

> [!TIP]
> Tip body.

> [!IMPORTANT]
> Important body.

> [!WARNING]
> Warning body.

> [!CAUTION]
> Caution body.

```python
# A comment
value = "sample"
def function(x):
    return x + 42
```

[^1]: A footnote.
"""

# Evaluate the actual computed styles and composite translucent backgrounds
# through the ancestor chain, rather than inferring browser colors from tokens.
_AUDIT = r"""(() => {
  const parse = s => {
    const a = s.match(/[\d.]+/g).map(Number);
    return [a[0]/255, a[1]/255, a[2]/255, a.length > 3 ? a[3] : 1];
  };
  const over = (fg, bg) => fg.slice(0, 3).map((c, i) => c*fg[3] + bg[i]*(1-fg[3]));
  const lum = rgb => rgb.map(c => c <= 0.04045 ? c/12.92 : ((c+0.055)/1.055)**2.4)
    .reduce((s, c, i) => s + c*[0.2126,0.7152,0.0722][i], 0);
  const walker = document.createTreeWalker(document.querySelector('.markdown-container'), NodeFilter.SHOW_TEXT);
  const failures = [], seen = [];
  while (walker.nextNode()) {
    const node = walker.currentNode;
    const text = node.textContent.trim();
    if (!text) continue;
    const el = node.parentElement, cs = getComputedStyle(el);
    if (cs.visibility !== 'visible' || cs.display === 'none') continue;
    const chain = [];
    let hidden = false;
    for (let e = el; e; e = e.parentElement) {
      const st = getComputedStyle(e);
      if (st.display === 'none' || Number(st.opacity) === 0) hidden = true;
      chain.push(st);
    }
    if (hidden || !el.getClientRects().length) continue;
    let bg = [1,1,1];
    for (const st of chain.reverse()) bg = over(parse(st.backgroundColor), bg);
    const fg = over(parse(cs.color), bg);
    const values = [lum(fg), lum(bg)].sort((a,b) => b-a);
    const ratio = (values[0]+0.05)/(values[1]+0.05);
    const label = `${el.tagName.toLowerCase()}.${el.className} ${text.slice(0, 35)}`;
    seen.push(label);
    if (ratio < 4.5) failures.push({label, ratio: +ratio.toFixed(2), fg: cs.color, bg});
    // WebKit applies ::selection to the selected element, which can differ
    // from the normal text foreground and may have a translucent background.
    if (el.matches('p, a, mark, .highlight span')) {
      const selection = getComputedStyle(el, '::selection');
      const sbg = over(parse(selection.backgroundColor), bg);
      const sfg = over(parse(selection.color), sbg);
      const selected = [lum(sfg), lum(sbg)].sort((a,b) => b-a);
      const sr = (selected[0]+0.05)/(selected[1]+0.05);
      if (sr < 4.5) failures.push({label: `selected ${label}`, ratio: +sr.toFixed(2), fg: selection.color, bg: sbg});
    }
  }
  return JSON.stringify({seen, failures});
})()"""


def test_webkit_computed_text_contrast_all_themes(tmp_path, monkeypatch):
    gi = pytest.importorskip("gi")
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    gi.require_version("WebKit2", "4.1")
    from gi.repository import GLib, Gtk

    if not Gtk.init_check([])[0]:
        pytest.skip("GTK display unavailable")
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions

    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "config"))
    monkeypatch.setenv("XDG_STATE_HOME", str(tmp_path / "state"))
    doc = tmp_path / "audit.md"
    doc.write_text(_SAMPLE, encoding="utf-8")
    app = MarkdownViewerApp(LaunchOptions(files=[str(doc)]))
    errors = []

    def pump_until(predicate, message):
        ctx = GLib.MainContext.default()
        deadline = time.monotonic() + 5
        while time.monotonic() < deadline:
            while ctx.pending():
                ctx.iteration(False)
            if predicate():
                return
            time.sleep(0.01)
        raise AssertionError(message)

    def scenario():
        try:
            tab = app.get_active_tab()

            def evaluate(script):
                result = []
                tab._eval_js(script, result.append)
                pump_until(lambda: bool(result), "WebKit did not respond")
                return result[0]

            # Include a dark-to-light return trip. The page background changes
            # immediately, so ink must not linger in the previous palette.
            for theme in (*THEME_ORDER, THEME_ORDER[0]):
                app.set_theme(theme)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if evaluate("document.documentElement.dataset.theme") == theme:
                        break
                    time.sleep(0.02)
                else:
                    raise AssertionError(f"WebKit did not render {theme}")
                result = json.loads(evaluate(_AUDIT))
                assert any("Note body" in label for label in result["seen"]), result
                assert any("comment" in label for label in result["seen"]), result
                assert not result["failures"], f"{theme}: {result['failures']}"
                # A slower machine may finish a transition before the audit runs.
                # Check the live rules as well, including the unhovered Copy button.
                transitions = evaluate("""JSON.stringify(
                    ['.markdown-container p a', 'button.code-copy-btn'].flatMap(selector => {
                        const style = getComputedStyle(document.querySelector(selector));
                        const durations = style.transitionDuration.split(',').map(parseFloat);
                        return style.transitionProperty.split(',').map(s => s.trim())
                            .filter((prop, i) => durations[i % durations.length] > 0 &&
                                ['all', 'color', 'background', 'background-color'].includes(prop))
                            .map(prop => selector + ': ' + prop);
                    })
                )""")
                assert not json.loads(transitions), f"{theme} mixes palettes: {transitions}"

            # A source-file line jump changes the background behind each syntax
            # span. Check that state in WebKit, not just the unhighlighted block.
            source = tmp_path / "source.py"
            source.write_text('# A comment\nvalue = "sample"\ndef function(x): return x + 42\n')
            tab = app.open_file(str(source))
            for theme in THEME_ORDER:
                app.set_theme(theme)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if evaluate("document.documentElement.dataset.theme") == theme and evaluate(
                        "!!document.querySelector('.mdv-source-view .mdv-code-line')"
                    ) == "true":
                        break
                    time.sleep(0.02)
                else:
                    raise AssertionError(f"WebKit did not render source in {theme}")
                assert evaluate("window.__markveilScrollToLine(1, 3)") == "true"
                result = json.loads(evaluate(_AUDIT))
                assert any("comment" in label for label in result["seen"]), result
                assert not result["failures"], f"{theme} highlighted source: {result['failures']}"

            diff = tmp_path / "changes.diff"
            diff.write_text("--- a/sample.txt\n+++ b/sample.txt\n@@ -1 +1 @@\n-old line\n+new line\n")
            tab = app.open_file(str(diff))
            for theme in THEME_ORDER:
                app.set_theme(theme)
                deadline = time.monotonic() + 5
                while time.monotonic() < deadline:
                    if evaluate("document.documentElement.dataset.theme") == theme and evaluate(
                        "!!document.querySelector('.diff-add')"
                    ) == "true":
                        break
                    time.sleep(0.02)
                else:
                    raise AssertionError(f"WebKit did not render diff in {theme}")
                result = json.loads(evaluate(_AUDIT))
                assert any("new line" in label for label in result["seen"]), result
                assert any("old line" in label for label in result["seen"]), result
                assert not result["failures"], f"{theme} diff: {result['failures']}"
        except BaseException as exc:  # noqa: BLE001
            errors.append(exc)
        finally:
            for tab in list(app.get_all_tabs()):
                tab.cleanup()
            app.window.destroy()
            app.quit()
        return False

    app.connect_after("activate", lambda _: GLib.idle_add(scenario))
    app.run(["md-viewer"])
    if errors:
        raise errors[0]
