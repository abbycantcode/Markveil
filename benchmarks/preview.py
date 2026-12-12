"""Run with a GTK display: .venv/bin/python -m benchmarks.preview"""

import argparse
import json
import os
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter, sleep


def benchmark(directory: Path, *, readme: bool = False, typing: bool = False) -> None:
    from mdviewer.app import MarkdownViewerApp
    from mdviewer.cli import LaunchOptions
    from mdviewer.tab import GLib, WebKit2

    if readme:
        guide = Path(__file__).resolve().parents[1] / "README.md"
    else:
        guide = directory / "guide.md"
        guide.write_text("".join(
            f"## Section {i}\n\nReview **module {i}**. See the `example`.\n\n"
            for i in range(600)
        ), encoding="utf-8")
    context = GLib.MainContext.default()

    def wait_until(ready):
        deadline = perf_counter() + 20
        while not ready():
            if perf_counter() >= deadline:
                raise TimeoutError("Timed out waiting for the WebKit preview")
            if not context.iteration(False):
                sleep(0.0005)

    start = perf_counter()
    app = MarkdownViewerApp(LaunchOptions(files=[str(guide)]))
    app.register(None)
    app.activate()
    tab = app.get_active_tab()
    loads = []

    def on_load_changed(_webview, event):
        if event == WebKit2.LoadEvent.FINISHED:
            loads.append(event)

    tab.webview.connect("load-changed", on_load_changed)

    def evaluate(script, *, loading_ok=False):
        result = []
        tab._eval_js(script, result.append)
        wait_until(lambda: result)
        if result[0] is None and not loading_ok:
            raise RuntimeError("WebKit could not evaluate the benchmark")
        return result[0]

    try:
        wait_until(lambda: loads)
        ready_heading = "#why-markveil" if readme else "#section-599"
        check = f"!!document.querySelector('{ready_heading}')"
        if not readme:
            check += " && document.querySelectorAll('.markdown-container > h2').length === 600"
        assert evaluate(check) == "true"
        print(f"Open file to confirmed DOM: {(perf_counter() - start) * 1000:.2f} ms")
        switches = []
        edits = []
        expected_tail = evaluate("document.querySelector('.markdown-container').lastElementChild.textContent")
        for i in range(7):
            for change_text, samples in ((False, switches), (True, edits)):
                tab.set_view_mode("edit")
                if change_text:
                    expected_tail = f"Edit {i}"
                    tab.source_buffer.insert(tab.source_buffer.get_end_iter(), "\n\n" + expected_tail)
                start = perf_counter()
                tab.set_view_mode("preview")
                wait_until(lambda: evaluate(
                    "document.querySelector('.markdown-container')?.lastElementChild?.textContent",
                    loading_ok=True,
                ) == expected_tail)
                samples.append((perf_counter() - start) * 1000)
        print(f"Edit to Preview, unchanged: {median(switches):.2f} ms")
        print(f"Edit to Preview, one new paragraph: {median(edits):.2f} ms")

        if not readme:
            selection = evaluate("""
                (() => {
                    const p = document.querySelector('.markdown-container').lastElementChild;
                    const range = document.createRange();
                    range.selectNodeContents(p);
                    const sel = window.getSelection();
                    sel.removeAllRanges();
                    sel.addRange(range);
                    const times = [];
                    for (let j = 0; j < 7; j++) {
                        const start = performance.now();
                        for (let i = 0; i < 50; i++) {
                            const {heading, quote} = JSON.parse(window.__markveilGetSelectionPayload());
                            if (heading !== 'Section 599' || quote !== 'Edit 6') throw Error(heading);
                        }
                        times.push((performance.now() - start) / 50);
                    }
                    return JSON.stringify(times);
                })()
            """)
            print(f"Find selected text's review heading: {median(json.loads(selection)):.3f} ms")

            other = directory / "other.md"
            other.write_text(guide.read_text().replace("Section", "Chapter"), encoding="utf-8")
            start = perf_counter()
            tab = app.open_file(str(other))
            wait_until(lambda: evaluate(
                "document.querySelector('#chapter-599')?.textContent.startsWith('Chapter 599')",
                loading_ok=True,
            ) == "true")
            print(f"Open second file to confirmed DOM: {(perf_counter() - start) * 1000:.2f} ms")

        tab.set_view_mode("split")
        if readme:
            lines = guide.read_text(encoding="utf-8").splitlines()
            line = next(i for i, text in enumerate(lines) if text.startswith("Most Linux Markdown tools"))
            selector = "#why-markveil + p"
        else:
            line, selector = 2, ".markdown-container > p"
        samples = []
        for i in range(7):
            # Type into an existing formatted paragraph near the top, away from EOF.
            marker = f"Revision {i}. "
            pos = tab.source_buffer.get_iter_at_line(line)
            start = perf_counter()
            tab.source_buffer.insert(pos, marker)
            wait_until(lambda: (evaluate(
                f"document.querySelector('{selector}')?.textContent",
                loading_ok=True,
            ) or "").startswith(marker))
            samples.append((perf_counter() - start) * 1000)
        print(f"Split edit to updated paragraph: {median(samples):.2f} ms")

        if typing:
            # Measure individual keystrokes after the split panes have settled,
            # separately from the original burst and initial syntax highlighting.
            tab.source_buffer.place_cursor(tab.source_buffer.get_iter_at_line(line))
            tab.source_view.grab_focus()
            prefix = ""
            times = []
            for char in "Check the first paragraph and verify every change.":
                ready_at = perf_counter() + 0.045
                wait_until(lambda: perf_counter() >= ready_at)
                prefix += char
                start = perf_counter()
                tab.source_buffer.insert_at_cursor(char)
                wait_until(lambda: (evaluate(
                    f"document.querySelector('{selector}')?.textContent",
                    loading_ok=True,
                ) or "").startswith(prefix + marker))
                times.append((perf_counter() - start) * 1000)
            print(f"Split typing, median: {median(times):.2f} ms")
            print(f"Split typing, p90: {sorted(times)[(9 * len(times) - 1) // 10]:.2f} ms")
    finally:
        for opened in app.get_all_tabs():
            opened.cleanup()
        app.window.destroy()
        app.quit()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--readme", action="store_true", help="Use Markveil’s README as a rich Markdown workload")
    parser.add_argument("--typing", action="store_true", help="Also measure paced single-character split edits")
    args = parser.parse_args()
    with TemporaryDirectory() as scratch:
        directory = Path(scratch)
        for key in ("XDG_CONFIG_HOME", "XDG_STATE_HOME", "XDG_CACHE_HOME"):
            os.environ[key] = str(directory / key.lower())
        benchmark(directory, readme=args.readme, typing=args.typing)
