<div align="center">
  <img src="assets/icons/markveil.svg" width="96" height="96" alt="Markveil logo" />
  <h1>Markveil</h1>
  <p><strong>Native GTK3 + WebKit2 Markdown studio for Linux and local coding-agent workflows.</strong></p>
  <p>Offline KaTeX &amp; Mermaid · Agentic Env browser · Watch mode · Visual diffs · 9 local agent CLIs · Portable <code>*.review.md</code> feedback</p>
  <p>
    <a href="https://github.com/abbycantcode/Markveil/actions/workflows/ci.yml"><img src="https://github.com/abbycantcode/Markveil/actions/workflows/ci.yml/badge.svg" alt="CI" /></a>
    <a href="https://github.com/abbycantcode/Markveil/releases/latest"><img src="https://img.shields.io/github/v/release/abbycantcode/Markveil?color=2f664a" alt="Latest Release" /></a>
    <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License" /></a>
    <img src="https://img.shields.io/badge/platform-Linux%20GTK3%20%2B%20WebKit2-2f664a" alt="Linux GTK3 + WebKit2" />
  </p>
</div>

<p align="center">
  <img src="docs/screenshots/folio-studio.png" alt="Markveil in Folio with three open files, labeled sidebar views, and a rendered revision flow diagram" width="100%" />
</p>

## Why Markveil

Most Linux Markdown tools fall into two groups: Electron workspaces that consume hundreds of megabytes of RAM, or bare readers that lack Mermaid diagrams, math, diffs, and live reload. **Markveil** (`markveil`, short alias `mdv`, compatibility alias `md-viewer`) is a native desktop app built for reading, editing, and reviewing technical Markdown, source files, and coding-agent artifacts with single-render startup and cached local rendering.

| Capability | Markveil (`mdv`) | Electron apps (Obsidian, VS Code) | Minimal viewers |
|---|---|---|---|
| Cold CLI startup | ~170 ms (single-render) | 1.5 – 4 s | <50 ms |
| Native GTK3 + WebKit2 | Yes (no Electron or Node) | No (Chromium) | Terminal or basic widget |
| Offline KaTeX + Mermaid | Bundled locally | Plugin or network dependent | Usually unsupported |
| Agentic Env discovery & classification | Built-in (global + project) | None | None |
| Watch mode + changed-block highlight | Built-in (`-w`) | External extension | None |
| Context, token & artifact inspector | Built-in | None | None |
| Portable `*.review.md` round-trip | Built-in (`Ctrl+Shift+M`) | None | None |
| Visual `--git-diff` and `--diff` | Built-in (`Ctrl+D`) | Git extension | Text only |
| Local CLI agents (9 CLIs, desktop `PATH`) | Built-in (`Ctrl+Shift+A`) | Paid add-on or extension | None |
| Clipboard Studio + [session history](#clipboard-history) | Built-in (`Ctrl+Shift+V` / `Super+V` when configured) | External tool | None |
| Local source & `#L42` / `#L10-L20` anchors | Built-in | Built-in (VS Code) | None |

Tradeoffs: Markveil targets Linux desktops with GTK3 and WebKit2GTK 4.1. It has no cloud sync, vault graph, or plugin marketplace.

## The Folio workspace

The [document launcher](docs/screenshots/documents.png) opens files, recent documents, and clipboard text. Folio uses an ivory reading surface and a light sidebar. Select a file under **Open documents**. Use **Outline** to jump to headings, **Context** for document metrics, **Comments** for review feedback, and **Agents** to browse agent files. Collapse the sidebar with `Ctrl+B` to give the document more room. When multiple files are open and the sidebar is hidden, their tabs move above the document.

New documents start in **Edit**. Existing files open in **Preview**. Choose **Split** from the toolbar’s view selector to edit alongside the rendered document. The application menu includes **Recent Files**, **Review & Agent**, and **View** submenus.

Closing the window or pressing `Ctrl+Q` saves a local session snapshot. Launch Markveil normally to reopen your tabs, including untitled drafts, unsaved edits, and unexported review comments. Use **Save** to write changes to the original file. Closing an individual tab still prompts before discarding unsaved work.

## Live demo: Watch mode & `*.review.md` round-trip

<p align="center">
  <img src="docs/demo/markveil-watch-review.gif" alt="A reviewer selects the rollback condition in PLAN.md, adds a comment, opens the exported review file, and watches the revised plan reload" width="100%" />
</p>

<p align="center"><sub>The reviewer asks for a measurable rollback threshold and exports the comment to <code>PLAN.review.md</code>. Watch highlights the updated threshold in the plan. <a href="docs/demo/markveil-watch-review.mp4">Watch the 20-second HD recording</a>.</sub></p>

## Screenshots

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/documents.png" alt="The document launcher shows file, new document, and clipboard actions above the recent files list" width="100%" />
      <p align="center"><strong>Document launcher.</strong> Open a recent file, start a draft, or paste from the clipboard. Each action shows its keyboard shortcut.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/agentic-env-folio.png" alt="The Agents view lists environments beside a release-review skill with its file classification and related checklist" width="100%" />
      <p align="center"><strong>Agent files (Folio).</strong> Browse global and project skills, agents, rules, and configs in the <strong>Agents</strong> view. Each classified file shows its type, scope, and related files above the document.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/sepia-review-comments.png" alt="The Sepia Comments view shows two anchored comments beside the release plan" width="100%" />
      <p align="center"><strong>Portable review comments (Sepia).</strong> Use <strong>Add</strong> or <code>Ctrl+Shift+M</code> to attach feedback to a selection in Preview or Edit. Export the review as a <code>*.review.md</code> sidecar.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/split-paper-editor.png" alt="Split live preview and editor in Paper theme with Outline sidebar" width="100%" />
      <p align="center"><strong>Split view (Paper).</strong> Edit Markdown beside its live preview with synchronized scrolling and a heading outline.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/visual-diff-review.png" alt="Side-by-side visual diff review in Obsidian theme" width="100%" />
      <p align="center"><strong>Visual diff review (Obsidian).</strong> Compare against previous watched revisions, <code>git HEAD</code>, or another file with heading context and word-level highlights.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/hero-obsidian-studio.png" alt="Obsidian Watch view highlights a changed rollback paragraph while Context shows token estimates" width="100%" />
      <p align="center"><strong>Watch mode &amp; Context inspector (Obsidian).</strong> Follow revisions on disk and inspect per-section token estimates.</p>
    </td>
  </tr>
</table>

## Workflows

### Capture and find notes

1. Run `mdv --quick-note` from another app’s launcher, or choose **Quick Note** from Markveil’s desktop actions. Type a thought. Enter starts a new line. **Ctrl+Enter** or **Esc** saves the note to the Inbox and closes the window. The first nonblank line supplies the title.
2. Open Studio, press **Ctrl+Shift+F** for **Find Notes**, and choose **Add folder…**. Select a directory containing existing Markdown or plain-text notes. Markveil searches its `.md` and `.txt` files in place. Removing the folder from search leaves the files on disk.
3. Type a phrase from the middle of a note and press **Enter** on the result to open the matching passage. **Inbox** and **Selected folders** work across launches. **This window** includes ordinary drafts open in the current Studio window. **Ctrl+F** searches the current document.

For capture from a desktop shortcut, open GNOME **Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts**, add the command `mdv --quick-note`, and choose an available key combination. On other desktops, use the keyboard settings for a custom command. If the desktop cannot find `mdv`, enter its full path from `command -v mdv`.

Inbox notes live in `$XDG_DATA_HOME/markveil/notes.sqlite3`, usually `~/.local/share/markveil/notes.sqlite3`. Use **Keep in Inbox** to keep a draft or a selected Clipboard History entry. Open an Inbox note in Studio and choose **Export Markdown…** to write a UTF-8 copy. Subsequent edits to the Inbox tab continue saving to the Inbox.

### Repeated observations

Leave a Quick Note in the Inbox or choose a project to group related notes. In **Find Notes**, use the project filter to narrow results, or select an Inbox note and choose **Move to project…**.

After a capture saves, **View earlier note** appears when Markveil finds a close match in the same project, or among other unassigned notes. Read the earlier entry and choose **Keep both** or **Append dated observation**. Appending adds the new observation and its date to the earlier entry. The original capture stays searchable. You can close Quick Note without answering the suggestion.

### Save a quotation with its source

Select a passage in the editor or preview, then choose **Add selection to note…** from the context menu or **Review & Agent**. Check the source, add an optional observation, and choose an existing Inbox note or create one. Editor selections include the source line range. Preview selections include the location Markveil can identify. A file link opens the source on this computer. A managed-note link opens its Inbox entry in Markveil, and its ID remains readable in exports. An unsaved draft uses its tab label.

For example, an exported excerpt from a local file can contain the following Markdown.

````markdown
### Excerpt

Source: [survey.md](file:///home/reader/Field%20notes/survey.md#L12) · line 12

```
The west plot retained water overnight.
```

**Observation**

Compare this with the east plot after the next rainfall.
````

### Park work for later

Choose **Park documents…**, select the tabs to close, and give the group a name. Use **Next step** for a reminder such as “Check the totals in the last table.” Markveil saves the group, including pending file edits and review comments, before closing the selected tabs.

Choose **Resume work…** from the welcome screen or the Studio menu. Select the group to reopen its documents at the saved cursor and see your next step. Other open tabs stay available. If a file has disappeared, Markveil keeps recoverable edits and review comments in a draft.

### Import unsaved Sublime Text buffers

In Studio, choose **Import Sublime workspace…** and open a named project's `.sublime-workspace` file. Preview the buffer names, snippets and sizes, select the drafts or unsaved file edits you want to keep, then choose **Import selected**. Each selected version becomes an Inbox note with its exact text. Opening it shows its Sublime source. A **File reference** has only a path and size in the workspace. Use **Add folder to Find Notes…** to search its original folder in place.

Markveil supports the text-buffer workspace format verified with Sublime Text build **4215**, up to **16 MiB** and **2,048 buffers**. This format stores unsaved text in `buffers[].contents` and maps open text sheets to buffers by index. A `.sublime-project` file contains the project definition. For another workspace format, open the buffers in Sublime, save the ones you need as `.txt` or `.md`, and add their folder in **Find Notes**.

Reopening the same workspace shows previously imported versions. Selecting one again counts it as skipped, including after its Inbox note was deleted. **Changed version** imports a separate note. Repeat detection uses the workspace's resolved path and a digest of the buffer text. Named buffers use the file path recorded by Sublime and its occurrence if repeated. Untitled buffers use their position in the buffer list. Moving the workspace or reordering untitled buffers can change which versions Markveil recognizes.

### Agentic environment discovery & classification
Markveil discovers and classifies coding-agent files offline across both global user directories (`~/.claude`, `~/.codex`, `~/.agents`, `~/.gemini`, `~/.cursor`, `~/.config/opencode`, `~/.grok`, plus standalone `~/.config/CLAUDE.md`, `~/.config/GEMINI.md`, and `~/.antigravity/GEMINI.md`) and project-local roots (repository-level `AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, `.cursorrules`, `MEMORY.md`, and local `.claude/`, `.codex/`, `.agents/`, `.gemini/`, `.cursor/`, `.opencode/`, `skills/`, `agents/`, `rules/`, `references/`, and `prompts/` folders).

- **Taxonomy.** Artifacts are tagged by environment (`claude`, `codex`, `gemini`, `agents`, `cursor`, `opencode`, `grok`, `project`), scope (`global` or `project`), and kind (`skill`, `agent`, `rule`, `command`, `reference`, `prompt`, `memory`, `config`).
- **Agent environments.** Open an environment in the **Agents** sidebar view or on the Welcome screen to browse its files. Search by name or path, or narrow the results by scope and file type. Scans run asynchronously off the GTK main thread.
- **File classification.** A classified file shows its type, scope, relative path, estimated tokens, triggers, globs, and related-file links above the document. **Context** also shows file metadata and links to nearby references and scripts.

### Watch mode
Open a file with `mdv -w PLAN.md` or press `Ctrl+Shift+W`. When an external tool or coding agent writes to the file on disk, Markveil reloads it through `Gio.FileMonitor` and highlights changed blocks in place (`[data-changed="true"]`). Use **Pause** to hold updates or **Follow** to scroll to changes as they arrive.

### Context and token inspector
Open the sidebar (`Ctrl+B` or `F9`) and switch to **Context** to inspect word count, byte size, reading time, and heuristic token estimates split across prose (~4.2 chars/token) and fenced code (~3.4 chars/token). Each heading shows its token share and flags sections over 2,000 estimated tokens.

For agentic documents, the inspector renders an **Agentic artifact** card (scope, triggers, globs, front-matter keys, and clickable sibling `references/` or `scripts/` links) and runs tailored checks:
- `SKILL.md`: verifies YAML front-matter contains `name` and `description`.
- Cursor `.mdc` rules: verifies `description` and `globs` or `alwaysApply`.
- `agent.md` definitions: verifies a heading or front-matter `name`/`description`.
- Local links: flags broken relative file links inside the document.

### Visual diff review
Press `Ctrl+D` or launch from a terminal with `--git-diff` or `--diff` to compare against the previous watched revision, `git HEAD`, or another file. Diffs display hunk counts, the nearest preceding Markdown heading, and word-level insertions and deletions in Unified or Side-by-Side layout.

### Review comments (`*.review.md`)
Attach anchored review feedback without leaving Markveil:
- Click **Add** in the **Comments** sidebar, press `Ctrl+Shift+M`, or right-click selected text in Preview and choose **Add Review Comment**.
- Selections from either Preview or the source Editor prefill the quote alongside the nearest section heading; edit any field and press `Ctrl+Enter` to save.
- Click **Export…** to write a sidecar file (`<stem>.review.md`, headed `# Review: <filename>`) or **Copy** to place the formatted Markdown on the clipboard.
- Opening a file with an existing `<stem>.review.md` sidecar loads those comments automatically so you can inspect, edit, or re-export them.
- Closing an individual tab with unexported comments prompts before discarding them. Quitting keeps them in the local session snapshot.

### Ask local agent
Press `Ctrl+Shift+A` to run a locally installed coding-agent CLI asynchronously against the active document (bounded to 32,000 characters) with built-in presets (`Summarize`, `Find Gaps`, `Check Architecture`, `Tighten Prose`) or a custom question.

- **9 supported CLIs:** `claude`, `codex`, `agy`, `cursor-agent`, `opencode`, `kimi`, `gemini`, `cline`, and `devin`.
- **Desktop-safe `PATH` discovery:** probes `~/.local/bin`, `nvm`/`fnm`/`volta`/`asdf`/`mise` shims, `~/.opencode/bin`, `~/.kimi-code/bin`, `~/.gemini/antigravity/bin`, `~/.cargo/bin`, `~/.bun/bin`, and system directories so desktop launches find CLIs even when login shell profiles were not sourced.
- **Default backend:** set `preferred_agent` in **Preferences** (or switch backends in the dialog to remember your choice).

### CLI and stdin piping

Opening a Markdown file from the file manager opens a tab in the running Studio. Opening the same file again focuses its tab and preserves unsaved edits. Use `mdv --new-window` for a separate Studio window.

Open multiple tabs, jump directly to `--line` or `--section`, launch split or edit views, or pipe command output into a rendered tab with `... | mdv -`.

### Clipboard studio (`Ctrl+Shift+V` / `Super+Shift+M`)
Press `Ctrl+Shift+V` inside Markveil, press `Super+Shift+M` globally on GNOME, or run `md-viewer-clipboard` / `mdv --clipboard` to open clipboard contents in studio mode:
- **On-demand HTML-to-Markdown.** A pure-Python `html.parser` converter turns copied rich HTML from browsers or docs into Markdown without a background daemon.
- **Smart Markdown preservation.** When plain text already looks like structured Markdown and the HTML payload is only an editor syntax-highlight wrapper, Markveil keeps the original Markdown intact.
- **Manual captures.** Explicit Studio captures are labelled as manual in History when background observation is off or unavailable. **Keep as Markdown** explicitly retains a converted clip.
- **Wayland and X11 reliability.** Reads and writes via GTK clipboard with `wl-paste`/`wl-copy`, `xclip`, and `xsel` fallbacks, and flushes clipboard ownership on shutdown so copied text stays available after closing Markveil.

### Clipboard History

Find and reuse text you copied earlier in the session. On supported desktops, opt in to background capture once. A lightweight process records plain text while the editor and picker are closed.

<p align="center">
  <img src="docs/screenshots/clipboard-history.png" width="440" alt="Markveil's Folio clipboard picker with search, five sample clips, and an Enter to copy hint" />
</p>

Open **Markveil Clipboard History** from your app launcher or run `mdv --clipboard-history`. On GNOME, choose **Set Super+V…** in the picker menu to open it with the Windows key plus V. A conflicting GNOME Notifications shortcut can be reassigned with your confirmation when Notifications has another configured shortcut. On other desktops, bind the picker command in your shortcut settings.

Search or scroll to a clip, then select it with a click or the arrow keys. Press **Enter** to copy its full text and close the picker. Paste in your destination app as usual. Press **Space** while the list has focus to preview a long clip, or choose **Preview** or **Open in Markveil** from the menu.

| Session | How to capture |
| --- | --- |
| **GNOME 46 Wayland** | Run `mdv --clipboard-history-install-gnome` from your GNOME session to install the bundled Shell extension and opt in. Sign out and back in once to load it. |
| **Native X11 with XFixes** | Choose **Enable capture…** in the picker menu. It also starts capture at future logins. |
| **Other Wayland sessions** | Open Clipboard Studio with `mdv --clipboard` to capture manually. |

History stays in memory and starts empty at each login. The defaults are 100 distinct clips of up to 64 KiB each. **History limits…** adjusts both within an overall 16 MiB cap. Use **Pause capture** before copying private text. **Clear history…** removes retained clips, and **Disable capture…** clears history and turns off capture at future logins. See the [desktop verification matrix](docs/clipboard-history-verification.md) for tested combinations.

### Clipboard projects

Open **Super+V → +**, name a project, and start copying when its recording indicator appears. Each new text clip appends to a Markdown document in Preview. Clips keep their order, repeated copies, and internal line breaks. Switch to Edit to revise the note or press **Ctrl+S** to save it. Saving keeps capture attached to that document.

Keep up to four projects open in one GNOME dock stack. The badges use the project initials, so **google-workspace** and **test-workspace** show **G** and **T**. The red stop badge identifies the project receiving copies. With one project, click to pause or resume. With several, click the stack and choose a project by name to start or stop recording, open its document, or close it. Right-click also opens the menu. Closing a project frees its slot and leaves the note open. The picker provides the same controls.

By default, project copies go only to the recording document. To keep them in ordinary history too, turn on **Also save project clips to clipboard history** in the picker menu and enable ordinary history capture. Pausing a project restores the previous history behavior. Starting a project never enables capture at future logins.

On GNOME 46, run `mdv --install-project-dock` and sign out and back in to load the bundled extension. This updates the dock controls and the GNOME Wayland capture bridge while preserving your history-at-login preference. Dash to Panel shows the stack beside the panel indicators, Ubuntu Dock shows it alongside apps, and stock GNOME shows it in the Activities dash. You can also pause a recording from **Super+V → Projects**.

### Technical & source file views
Open structured data, diagrams, agentic rules, and source code directly in Markveil:
- **Structured & diagram files:** `.json`, `.jsonc`, `.yaml`, `.yml`, `.toml`, `.diff`, `.patch`, `.mmd`, `.mermaid`, `.txt`, `.log`, `.csv`, and `.tsv`. JSON, JSONC, YAML, and TOML views display parse validity badges alongside syntax-highlighted or collapsible tree output.
- **Source & rule files:** `.mdc`, `.rules`, `.cursorrules`, `Makefile`, `Dockerfile`, and common source extensions (`.py`, `.sh`, `.js`, `.ts`, `.tsx`, `.jsx`, `.rs`, `.go`, `.c`, `.cpp`, `.css`, `.html`, `.sql`, `.rb`, `.java`, `.kt`, `.swift`, `.lua`, `.nix`, `.tf`, `.proto`, and more) render with Pygments highlighting and line gutters.
- **Line-anchor navigation:** clicking local links with `#L42` or `#L10-L20` fragments (for example, `[app.py](mdviewer/app.py#L42)`) opens the file in Markveil and scrolls to and highlights the target line or range.

## Installation

### 1. Install system prerequisites

**Ubuntu / Debian:**

```bash
sudo apt install python3-venv python3-gi gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-gtksource-3.0 python3-pygments python3-markdown python3-yaml
```

**Fedora:**

```bash
sudo dnf install gtk3 webkit2gtk4.1 gtksourceview3 python3-gobject python3-pygments python3-markdown python3-pyyaml
```

**Arch Linux (manual or local PKGBUILD):**

```bash
sudo pacman -S gtk3 webkit2gtk-4.1 gtksourceview3 python-gobject python-pygments python-markdown python-yaml
```

Or build and install the system package directly with the included [`packaging/aur/PKGBUILD`](packaging/aur/PKGBUILD):

```bash
cd packaging/aur && makepkg -si
```

### 2. Run `setup.sh` (from a git clone)

```bash
git clone https://github.com/abbycantcode/Markveil.git
cd Markveil
bash setup.sh
```

`setup.sh` uses [`uv`](https://docs.astral.sh/uv/) when installed and otherwise falls back to system `python3 -m venv --system-site-packages` (reusing distro `markdown` and `pyyaml` packages when already installed). It performs six steps:
1. Marks `markveil`, `mdv`, `md-viewer`, `md-viewer-clipboard`, and `md_viewer.py` executable.
2. Creates `.venv` with `--system-site-packages` and ensures `markdown` and `pyyaml` are available.
3. Verifies GTK3, WebKit2 4.1, GtkSourceView 3/300, Pygments, `mdviewer` imports, icons, and bundled KaTeX and Mermaid assets.
4. Symlinks `markveil`, `mdv`, `md-viewer` (compatibility alias), and `md-viewer-clipboard` into `~/.local/bin/`.
5. Installs SVG and PNG icons into `~/.local/share/icons/hicolor/`, installs `.desktop` entries into `~/.local/share/applications/`, and sets `dev.abby.markveil.desktop` as the default handler for `text/markdown` and `text/x-markdown` without changing `.json` or `.txt` defaults.
6. Registers `Super+Shift+M` for Clipboard Studio on GNOME and attempts `Super+V` for History if the chord is free. Other desktops can assign their own shortcut to `mdv --clipboard-history`.

After upgrading an older installation, reopen Markveil. If a GNOME dock shortcut still points to the old desktop entry, pin Markveil again from the app grid.

## CLI reference

`markveil`, `mdv`, and `md-viewer` accept the same arguments.

```bash
# Open one or more files in tabs
mdv README.md docs/architecture.md

# Open in Watch mode at a heading or line
mdv -w --section "Rollout" PLAN.md
mdv -w --line 42 NOTES.md

# Open directly in Edit or Split view
mdv -e notes.md
mdv -s notes.md

# Minimal reader or read-only mode
mdv -q spec.md
mdv --readonly release-notes.md

# Visual diff against git HEAD or between two files
mdv --git-diff README.md
mdv --diff PLAN.v1.md PLAN.v2.md

# Pipe command output or Markdown via stdin
git diff --stat | mdv -
cat report.md | mdv

# Launch Clipboard studio with a theme override
mdv --clipboard --theme obsidian
```

| Flag | Description |
|---|---|
| `files` | Files to open, or `-` to read Markdown from `stdin` |
| `-e`, `--edit` | Open in source editor view |
| `-s`, `--split` | Open in side-by-side split edit/preview mode |
| `-w`, `--watch` | Enable Watch mode (live reload and changed-block highlight) |
| `-q`, `--quick` | Minimal reader mode |
| `--new-window` | Open a separate Studio window |
| `--quick-note` | Capture a multiline Inbox note |
| `--readonly` | Disable editing and saving |
| `--clipboard` | Open system clipboard with HTML-to-Markdown conversion |
| `--clipboard-history` | Open the session clipboard history picker |
| `--install-project-dock` | Install or update the Clipboard Projects extension on GNOME 46 |
| `--clipboard-history-shortcut` | Assign Super+V to History on GNOME if the chord is free |
| `--diff FILE_A FILE_B` | Compare two files in diff view |
| `--git-diff FILE` | Compare working-tree file against `git HEAD` |
| `--line N` | Jump to 1-based line `N` on open |
| `--section NAME` | Jump to heading `NAME` on open |
| `--theme NAME` | Override theme: `auto`, `folio`, `paper`, `obsidian`, `sepia`, `nordic` |
| `--version` | Print Markveil version and exit |

## Keyboard shortcuts

### Application and editor

| Action | Shortcut |
|---|---|
| New tab | `Ctrl+N` |
| Open | `Ctrl+O` |
| Find Notes | `Ctrl+Shift+F` |
| Close tab | `Ctrl+W` |
| Save | `Ctrl+S` |
| Save as | `Ctrl+Shift+S` |
| Cycle view (Preview / Split / Edit) | `Ctrl+E` |
| Toggle split | `Ctrl+\` |
| Refresh | `Ctrl+R` |
| Toggle sidebar | `Ctrl+B` / `F9` |
| Find | `Ctrl+F` |
| Find and replace | `Ctrl+H` |
| Add review comment | `Ctrl+Shift+M` |
| Open Clipboard Studio | `Ctrl+Shift+V` |
| Toggle Watch mode | `Ctrl+Shift+W` |
| Diff view | `Ctrl+D` |
| Ask local agent | `Ctrl+Shift+A` |
| Cycle theme (`Folio` / `Paper` / `Obsidian` / `Sepia` / `Nordic`) | `Ctrl+T` |
| Print or export PDF | `Ctrl+P` |
| Zoom | `Ctrl++` / `Ctrl+-` / `Ctrl+0` |
| Link history | `Alt+Left` / `Alt+Right` |
| Switch tabs | `Ctrl+Tab` / `Ctrl+Shift+Tab` |
| Copy file path | `Ctrl+Shift+C` |
| Shortcuts | `Ctrl+?` / `F1` |
| Quit | `Ctrl+Q` |

### Vim editing

Open **☰ → Preferences…**, turn on **Vim editing (Normal / Insert)**, and click **Apply**. Click the source pane in **Edit** or **Split** view. The status bar shows **NORMAL** when keys are commands and **INSERT** when you can type text. Press `i` to start typing and `Esc` to return to Normal. Turn the preference off to return to ordinary editing. Preview Vim navigation has its own switch.

| Normal-mode keys | Action |
|---|---|
| `h` / `j` / `k` / `l` | Move left / down / up / right |
| `w` / `b` | Move to the next / previous word |
| `0` / `$` | Move to the beginning / end of the line |
| `gg` / `G` | Jump to the first / last line |
| `i` / `a` | Insert before / after the cursor |
| `I` / `A` | Insert at the first nonblank character / end of the line |
| `o` / `O` | Open a line below / above and enter Insert mode |
| `x` / `dd` / `ciw` | Delete the character / delete the line / change the word under the cursor |
| `u` | Undo |

Use **Ctrl+S** to save and **Ctrl+F** to find text in either mode.

### Preview Vim navigation

| Action | Keys |
|---|---|
| Scroll down / up | `j` / `k` |
| Half-page down / up | `d` / `u` |
| Top / bottom of document | `gg` / `G` |
| Previous / next heading | `[` / `]` |
| Open find bar | `/` |

### Global

| Action | Shortcut |
|---|---|
| Clipboard studio | `Super+Shift+M` |

## Security

Markveil renders untrusted Markdown inside a restricted local WebKit2 context and bounds filesystem scanning:

1. **Per-render CSP nonces.** Every render generates a fresh `secrets.token_urlsafe(16)` nonce. The document CSP enforces `default-src 'none'`, `script-src 'nonce-<nonce>'`, `connect-src 'none'`, `media-src 'none'`, `object-src 'none'`, and `frame-src 'none'`.
2. **HTML parser allowlist sanitization.** `mdviewer/sanitizer.py` parses rendered HTML with Python's `html.parser.HTMLParser`. It strips dangerous tags and their content (`script`, `style`, `iframe`, `frame`, `frameset`, `object`, `embed`, `applet`, `noscript`, `template`, `textarea`, `select`, `form`, `meta`, `base`, `link`, `svg`), removes all `on*` event attributes, `srcdoc`, `formaction`, and arbitrary inline `style` (allowing only `text-align` on `th` and `td`), restricts `<input>` to task checkboxes, and rejects `javascript:`, `vbscript:`, `data:text/html`, and `data:image/svg+xml` URLs.
3. **Strict Mermaid mode.** KaTeX and Mermaid containers are restored from escaped attributes after HTML sanitization, and Mermaid runs with `securityLevel: "strict"`.
4. **WebKit2 isolation.** WebKit2 settings enforce `allow_universal_access_from_file_urls(False)` and `enable_page_cache(False)`. External links open in the system browser through `decide-policy`.
5. **Remote image gate & backslash URL hardening.** Remote `http:`, `https:`, and protocol-relative `//` image sources are blocked by default (`allow_remote_images = False`) and rewritten to `data-blocked-src` placeholders until you allow them. Backslashes outside `data:` URIs are normalized to `/` before URL classification so `\\host\img.png` or `/\host/img.png` cannot bypass the gate.
6. **Agentic scanner denylists.** `mdviewer/agentic_env.py` never traverses session, transcript, or cache directories (`sessions`, `archived_sessions`, `session-env`, `brain`, `conversations`, `projects`, `chats`, `history`, `file-history`, `shell-snapshots`, `paste-cache`, `telemetry`, `backups`, `cache`, `logs`, `debug`, `.git`, `node_modules`, `.venv`, `worktrees`, and others), skips sensitive filenames (`*credentials*`, `*auth*`, `*secret*`, `*token*`, `*accounts*`, `.env*`, `*.sqlite*`, `*.db`, `*.jsonl`, `*.key`, `*.pem`), caps traversal at depth 4 and head reads at 2,048 bytes, and never reads the bodies of config files.

See [`SECURITY.md`](SECURITY.md) for the full security policy and how to report vulnerabilities privately.

## Agent skill

Coding agents (Claude Code, Codex, OpenCode, Antigravity, Cursor) can load [`skills/markveil/SKILL.md`](skills/markveil/SKILL.md) to open plans in Watch mode, launch `--git-diff` reviews, pipe terminal output to `mdv -`, and apply exported `*.review.md` feedback files.

## Dependencies

- Python 3.12+ (system)
- PyGObject / GTK 3 (`python3-gi`, `gir1.2-gtk-3.0`)
- WebKit2GTK 4.1 (`gir1.2-webkit2-4.1`)
- GtkSourceView 3 / 300 (`gir1.2-gtksource-3.0` or `gir1.2-gtksource-300`)
- Pygments (`python3-pygments`)
- `markdown` and `pyyaml` (installed into `.venv` via `uv`)
- Bundled offline assets in `assets/vendor/`: KaTeX and Mermaid

## Contributing

Contributions — including distro packaging (AUR, Flatpak, Nix, RPM), bug fixes, and accessibility improvements — are welcome. See [`CONTRIBUTING.md`](CONTRIBUTING.md) for development setup, test commands, and security invariants.

## License

Markveil is released under the [MIT License](LICENSE).
