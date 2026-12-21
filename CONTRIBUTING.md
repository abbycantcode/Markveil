# Contributing to Markveil

[Report a bug](https://github.com/abbycantcode/Markveil/issues/new) with your Markveil version, Linux distribution, desktop and steps to reproduce it. Use sample text in clipboard or board reports. [Report vulnerabilities privately](SECURITY.md).

## Development setup

Follow the [source installation guide](docs/install.md#system-packages). In the checkout, install the test and lint tools.

```bash
uv pip install --python .venv/bin/python pytest ruff
# or: .venv/bin/python -m pip install pytest ruff
```

## Running tests and lint

The test suite opens real GTK 3 windows with WebKit2.

```bash
.venv/bin/python -m pytest -v
```

For a headless run, use a private X11 display and session bus. Clear the Wayland display for this command so the clipboard service detects X11.

```bash
env -u WAYLAND_DISPLAY GDK_BACKEND=x11 XDG_SESSION_TYPE=x11 MARKVEIL_TEST_X11=1 \
  WEBKIT_DISABLE_COMPOSITING_MODE=1 WEBKIT_DISABLE_DMABUF_RENDERER=1 LIBGL_ALWAYS_SOFTWARE=1 \
  xvfb-run -a -s "-screen 0 1440x900x24" \
  dbus-run-session -- .venv/bin/python -m pytest -v
```

Run these checks before opening a PR.

```bash
.venv/bin/python -m ruff check --select E4,E7,E9,F mdviewer/ tests/ scripts/ md_viewer.py
for file in setup.sh markveil mdv md-viewer md-viewer-clipboard scripts/*.sh packaging/aur/*.sh packaging/aur/PKGBUILD; do
    bash -n "$file" || exit 1
done
```

## Where to find the code

| Path | Responsibility |
| --- | --- |
| `mdviewer/cli.py` | Argument parsing, stdin piping, lazy GTK import |
| `mdviewer/app.py` | Main window, tabs, theme switching, actions, shortcuts |
| `mdviewer/tab.py` | Per-tab Preview/Split/Edit widgets, Watch mode (`Gio.FileMonitor`), diff view |
| `mdviewer/sidebar.py` | Open documents list and sidebar tabs (Outline, Context, Comments, Agents) |
| `mdviewer/markdown_engine.py` | Markdown, KaTeX, Mermaid, technical/source renderers, CSP assembly |
| `mdviewer/sanitizer.py` | `html.parser.HTMLParser` allowlist sanitizer and URL/image hardening |
| `mdviewer/agentic_env.py` | Local agent files and scan exclusions |
| `mdviewer/context_inspector.py` | Heuristic token counts, section warnings, and artifact checks |
| `mdviewer/diff_engine.py` | Unified and side-by-side diffs with heading context and word highlights |
| `mdviewer/review_comments.py` | `*.review.md` sidecar creation, parsing, and round-trip export |
| `mdviewer/clipboard.py` | HTML conversion and Wayland/X11 clipboard access |
| `mdviewer/agent_cli.py` | Async local coding-agent CLI runner (`shell=False`, desktop-safe `PATH`) |
| `mdviewer/themes.py` / `gtk_styles.py` | Seven shared palettes, document colors and scoped GTK3 CSS |
| `mdviewer/history.py` / `history_app.py` | Session clipboard history and capture service |
| `mdviewer/live_clipboard.py` | Clipboard history in the main window |
| `mdviewer/boards.py` / `board_window.py` | Board storage, conversations and replies |
| `mdviewer/board_layout.py` / `board_team.py` | Responsive board panes, participant details and the reply timeline |
| `mdviewer/clip_views.py` | Shared picker and Live Clipboard rows, text preview and divider sizing |
| `assets/vendor/` | Bundled offline Geist fonts, KaTeX and Mermaid assets |
| `packaging/` | Distro packaging definitions (e.g. `packaging/aur/PKGBUILD`) |

## Pull request checklist

- Keep each PR focused. Add a test for a bug fix or behavior change and run the checks above.
- Preserve the [security rules](SECURITY.md) for document rendering, agent file scans and CLI calls.
- Update the [usage guide](docs/usage.md) for new commands or shortcuts, the [installation guide](docs/install.md) for setup changes and the [agent skill](skills/markveil/SKILL.md) for agent workflows.
- For UI changes, follow the [design guidelines](DESIGN.md). Check a populated GTK window at 540 px and at desktop width. Update affected scenes, state checks, captions and alt text.
- Keep version changes in release PRs. Follow the [release guide](docs/releases.md) and [inspect the preview](docs/appearance.md#release-previews) before merging. A version increase on `main` starts publication.
