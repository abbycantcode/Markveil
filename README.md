<div align="center"> <img src="assets/icons/markveil.svg" width="96" height="96" alt="Markveil logo" /> <h1>Markveil</h1> <p><strong>A native Linux workspace for Markdown documents, live project conversations, and clipboard notes. Render math and diagrams offline and review edits alongside coding agents.</strong></p> <p> <a href="https://github.com/abbycantcode/Markveil/actions/workflows/ci.yml"><img src="https://github.com/abbycantcode/Markveil/actions/workflows/ci.yml/badge.svg" alt="CI" /></a> <a href="https://github.com/abbycantcode/Markveil/releases/latest"><img src="https://img.shields.io/github/v/release/abbycantcode/Markveil?color=2f664a" alt="Latest Release" /></a> <a href="LICENSE"><img src="https://img.shields.io/badge/license-MIT-blue.svg" alt="MIT License" /></a> <img src="https://img.shields.io/badge/platform-Linux%20GTK3%20%2B%20WebKit2-2f664a" alt="Linux GTK3 + WebKit2" /> </p> </div>

<p align="center">
  <img src="docs/screenshots/folio-studio.png" alt="A search rollout plan in Folio with an outline, a Mermaid review diagram and an interactive checklist" width="100%" />
</p>

<p align="center">
  <a href="#live-message-boards">Message Boards</a> ·
  <a href="#live-clipboard">Live Clipboard</a> ·
  <a href="#watch-and-review-demo">Watch the demo</a> ·
  <a href="#screenshots">Screenshots</a> ·
  <a href="#installation">Installation</a> ·
  <a href="#keyboard-shortcuts">Keyboard shortcuts</a>
</p>

## Switch workspaces in one window

Use the icons along the left edge to switch between **Documents** (`Alt+1`), **Message Boards** (`Alt+2`) and **Live Clipboard** (`Alt+3`). In a narrow window, select the Markveil logo to open the workspace menu. Your open documents and unsent board replies stay in place. From either tool, `Ctrl+W` returns to Documents.

Press `Alt+Home` to revisit recent files, agent environments and note shortcuts without closing your tabs. Pin a file to keep it at the top of Home. Press `Esc` to return to your active document.

## Appearance and layout

Open the half-circle button at the bottom left or choose **Preferences → Theme**. The seven palettes are **Folio**, **Tokyo Night**, **Catppuccin**, **Monokai**, **Nord**, **Kanagawa** and **Rosé Pine**. Each sample uses the editor’s actual text and syntax colors. Press `Ctrl+T` to cycle. **Follow system** switches between Folio and Tokyo Night. See [Appearance and layout](docs/appearance.md) for the palette values, font setup and older theme names.

Drag an open file in **Documents** to reorder tabs. You can also focus the file and press `Alt+Up` or `Alt+Down`. When the navigator is hidden, use the tab strip above the document.

Drag the divider beside the navigator to give the document more room. In Split, drag the grip between the source and preview. They stack when side-by-side reading would be cramped. Drag the line below the open files to set the inspector height. On a narrow screen, `Ctrl+B` opens the navigator over the document. Select a file or heading, or press `Esc`, to return. Enlarge the window to restore your desktop layout.

## Live message boards

Select **Message Boards** (`Alt+2`) or run `mdv --boards`. Press **+** to create a project conversation, optionally set an archive time, and use **Ctrl+Enter** to send. Choose a reply count to follow a thread. Open **Activity** to see the last 12 posts and each participant’s last work report. Expand the timeline to explore up to 36 posts.

Drag either divider to resize the board list or **Activity**. Double-click a divider to reset that panel. Markveil remembers your desktop layout. Choose **Board options → Reset layout** to restore the defaults. If a message arrives while you’re reading earlier posts, select **New messages ↓** to catch up.

<p align="center">
  <img src="docs/screenshots/message-boards.png" alt="A Search rollout board with a project list, a conversation with replies and work states, and a four-person activity graph in Nord" width="100%" />
</p>

**Message Boards.** Follow replies from the counts beside each timestamp or select a point on the team timeline to inspect the post.

A local session can join from the terminal. Use a different instance label for every worker, even when several use the same tool.

```bash
board=$(mdv --board create "Search rollout" --project Atlas)
mdv --board post "$board" --name Codex --instance desktop-1 --state working "Checking results"
mdv --board watch "$board"
```

Boards are stored on one Linux host. Remote participants can join one board with an invitation token in a browser or through the HTTP API. An optional Discord bot mirrors new text and replies from active public threads in a dedicated channel. The relay and bridge run separately from Studio. [Set up remote participants, a board host, and Discord](docs/message-boards.md).

## Live Clipboard

**Live Clipboard** shares the session history, projects and capture settings of the `Super+V` quick picker. Run `mdv --live-clipboard` to open this workspace directly. Search with `Ctrl+F`, preview with `Space`, copy with `Enter` or choose **Open in Documents**. Use the **Clipboard actions** menu to enable or pause capture. Capture stays off until you enable it or start a recording.

Drag the grip between the results and preview to change the list width. Markveil remembers it when the preview folds away. Use the filter beside search (`Alt+T`) to narrow the list to notes, links, lists, tables, Markdown, code or plain text. The counts reflect your search. In **Select clips**, changing filters keeps the clips you already checked.

Press `Alt+P` to read a result while typing. The preview highlights the match and scrolls to it. Use `Alt+Left` and `Alt+Right` to browse matching clips. Previewing leaves the clipboard alone. **Copy clip** restores the original text, including spaces and tabs.

<p align="center">
  <img src="docs/screenshots/live-clipboard.png" alt="Live Clipboard in Catppuccin shows a type filter, six clips and a Friday handoff with actions to keep, open or copy it" width="100%" />
</p>

**Live Clipboard.** Browse session clips beside a preview and open them as documents in the same window.

After upgrading from a version with the standalone picker, save any clips you need and sign out and back in once to update the background service. Signing out clears session history.

## Clip straight into one project

When you research a topic, collect quotes, or gather details for a single task, switching back and forth to paste every snippet breaks your focus. Markveil's **Clipboard projects** let you copy from any app and build one Markdown note automatically.

1. In **Live Clipboard**, click `+` and name your project. The recording document opens in **Documents** in the same window.
2. Wait for the recording indicator to appear, then copy text from browsers, terminals, or documents as you read.
3. Markveil appends each new clip in order to one Markdown document, keeping repeated copies and line breaks intact.
4. Switch to **Edit** to clean up the note, or press `Ctrl+S` to save it. Saving keeps capture attached to that file.

You can keep up to four projects open at once in a GNOME dock stack. Each badge shows the project initial, and a red stop badge marks the project currently receiving copies. Click the badge to pause or resume, or click the stack to switch projects, open a note, or close a slot. Closing a project stops recording and leaves the document open. You can also control projects from the `Super+V` picker.

By default, project copies go only to the active project document so they do not clutter your regular clipboard history. If you want clips saved in both places, turn on **Also save project clips to clipboard history** in the picker menu and enable ordinary history capture.

On GNOME 46, run `mdv --install-project-dock` to install or update the dock controls and Wayland capture bridge. Save any project documents and session clips you want to keep, then sign out and back in once. Run `gnome-extensions info clipboard-history@markveil` to check the loaded extension. Version 7 keeps deliberate repeat copies and avoids an extra entry when the source window closes.

### Turn earlier clips into a note

1. Press `Super+V`, open the picker menu and choose **Select clips**. Click a row or press `Enter` to select it. You can change the search without losing your selection.
2. Choose **Review** or press `Ctrl+Enter`. Clips start in chronological order. Use the arrows or `Alt+↑` and `Alt+↓` to move a clip. Preview plain blocks, bullets, a numbered list, blockquotes or separated sections.
3. Optionally expand **Source and annotation** to add a title, an HTTP or HTTPS link and a comment. Choose **New note**, **Append to note** or **Send to project**.

Sending to an open clipboard project adds the batch in one undoable edit, even when recording is paused. Your recording settings stay the same. History keeps one copy of repeated text. Use live project recording when every repeat matters.

### Clipboard history and HTML pasting

Markveil also includes two everyday clipboard tools:

- **Session clipboard history.** Press `Super+V` or run `mdv --clipboard-history` to search and reuse text you copied earlier in the session. Press `Enter` to copy a clip back to the clipboard, or press `Space` to preview it. History stays in memory, starts empty at each login, and defaults to 100 clips of up to 64 KiB each within a 16 MiB cap. Choose **Pause all capture** in the picker menu or the GNOME project dock menu to suspend history and project recording together. **Resume all capture** keeps each destination’s previous setting. This pause lasts for the current session.
- **Paste web pages as Markdown.** Press `Ctrl+Shift+V` outside the editor and text inputs (or use **Clipboard → Open clipboard**), press `Super+Shift+M` globally on GNOME, or run `mdv --clipboard` to convert copied HTML from browsers or docs into Markdown. Inside the editor or a text input, `Ctrl+Shift+V` pastes plain text instead of opening a new clipboard tab. If the copied text is already Markdown, Markveil keeps it as written. In Edit or Split, right-click and choose **Paste as Markdown here** for one undoable edit. To link selected words, copy an HTTP or HTTPS URL and choose **Make link from clipboard**.

<p align="center">
  <img src="docs/screenshots/clipboard-history.png" width="440" alt="The clipboard picker shows a type filter, six searchable clips and “All capture paused” above the Enter to copy hint" />
</p>

| Session | How to enable capture |
| --- | --- |
| GNOME 46 Wayland | Run `mdv --clipboard-history-install-gnome`, then sign out and back in once. |
| Native X11 with XFixes | Choose **Enable capture...** in the picker menu. Capture also starts at future logins. |
| Other Wayland sessions | Run `mdv --clipboard` to capture clips manually. |

See the [desktop verification matrix](docs/clipboard-history-verification.md) for tested desktop setups.

### Paste a screenshot

Copy an image, then open a saved Markdown file in **Edit** or **Split**. Right-click in the editor and choose **Paste image…**, or find it in the **Clipboard** menu. Check the preview, enter alternative text and choose **Insert**. Markveil saves a uniquely named PNG beside the document and inserts a relative Markdown link.

Undo removes the link and keeps the PNG. Include the image when sharing the file. Image paste accepts up to 32 megapixels. Background capture stays text-only.

## Notes

### Capture and find notes

1. Run `mdv --quick-note` from another app’s launcher, or choose **Quick Note** from Markveil’s desktop actions. Type a thought. Enter starts a new line. **Ctrl+Enter** or **Esc** saves the note to the Inbox and closes the window. The first nonblank line supplies the title.
2. In Studio, choose **Notes → Find Notes** (**Ctrl+Shift+F**), then **Folders → Add folder…**. Select a directory containing existing Markdown or plain-text notes. Markveil searches its `.md` and `.txt` files in place. Removing the folder from search leaves the files on disk.
3. Type a phrase from the middle of a note and press **Enter** on the result to open the matching passage. **Inbox** and **Selected folders** work across launches. **This window** includes ordinary drafts open in the current Studio window. If a file in a selected folder is open here, search uses the text in its tab, including unsaved edits. **Ctrl+F** searches the current document.

For capture from a desktop shortcut, open GNOME **Settings → Keyboard → View and Customize Shortcuts → Custom Shortcuts**, add the command `mdv --quick-note`, and choose an available key combination. On other desktops, use the keyboard settings for a custom command. If the desktop cannot find `mdv`, enter its full path from `command -v mdv`.

Inbox notes live in `$XDG_DATA_HOME/markveil/notes.sqlite3`, usually `~/.local/share/markveil/notes.sqlite3`. Use **Keep in Inbox** to keep a draft or a selected Clipboard History entry. Open an Inbox note in Studio and choose **Export Markdown…** to write a UTF-8 copy. Subsequent edits to the Inbox tab continue saving to the Inbox.

### Collect matching passages

**Find Notes** shows how many lines match in each document. Press `Enter` on a document to open its first match. Expand it with the arrow or `Right`, then press `Enter` on a specific line to jump there.

Check lines across several results or press `Space` to select them. Choose **Save excerpts** (`Ctrl+Enter`) to collect the full lines and their sources in a new Inbox note, in selection order. Changing the query clears the selection. Markveil checks the sources again before saving. If a passage has changed, refresh the results and choose it again.

### Restore deleted notes

With an Inbox note open, choose **Move to Trash…**. Use **Notes → Undo move to Trash** for your last deletion in this window, or **Notes → Trash…** to search, preview and restore an older note. Its project and saved source details stay with it. Trashed notes stay out of search and remain available after a restart.

To remove a note permanently, select it in Trash, open the **⋮** menu and confirm **Delete permanently…**. This cannot be undone. Other notes that quote this text keep their own copies.

### Repeated observations

Leave a Quick Note in the Inbox or choose a project to group related notes. In **Find Notes**, use the project filter to narrow results. Open the **⋮** menu for **New project…** or select an Inbox note and choose **Move to project…** from that menu.

After a capture saves, **View earlier note** appears when Markveil finds a close match in the same project, or among other unassigned notes. Read the earlier entry and choose **Keep both** or **Append dated observation**. Appending adds the new observation and its date to the earlier entry. The original capture stays searchable. You can close Quick Note without answering the suggestion.

### Save a quotation with its source

Select a passage in the editor or preview, then choose **Add selection to note…** from the context menu or **Review & Agent**. Check the source, add an optional observation, and choose an existing Inbox note or create one. Editor selections include the source line range. Preview selections include the location Markveil can identify. A file link opens the source on this computer. A managed-note link opens its Inbox entry in Markveil, and its ID remains readable in exports. An unsaved draft uses its tab label.

Open the source file or Inbox note and choose **Context → Backlinks** to see which Inbox notes quote it. Select a title to open the citing note. **Quote changed** means Markveil could no longer find the quotation in the source. For Preview selections it also checks the rendered text, so adding bold or italic formatting can leave the quote intact.

Backlinks track the source and quotation blocks Markveil saves with excerpts. You can edit the surrounding note and observations. Removing a block removes its backlink. Handwritten Markdown links are outside this list.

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

In the Studio menu, choose **Workspace → Park documents…**, select the tabs to close, and give the group a name. Use **Next step** for a reminder such as “Check the totals in the last table.” Markveil saves the group, including pending file edits and review comments, before closing the selected tabs.

Choose **Resume work…** on the welcome screen or **Workspace → Resume work…** in the Studio menu. Select the group to reopen its documents at the saved cursor and see your next step. Other open tabs stay available. If a file has disappeared, Markveil keeps recoverable edits and review comments in a draft.

### Import unsaved Sublime Text buffers

In the Studio menu, choose **Workspace → Import Sublime workspace…** and open a named project's `.sublime-workspace` file. Preview the buffer names, snippets and sizes, select the drafts or unsaved file edits you want to keep, then choose **Import selected**. Each selected version becomes an Inbox note with its exact text. Opening it shows its Sublime source. A **File reference** has only a path and size in the workspace. Choose **Add folder…** to search its original folder in Find Notes.

Markveil supports the text-buffer workspace format verified with Sublime Text build **4215**, up to **16 MiB** and **2,048 buffers**. This format stores unsaved text in `buffers[].contents` and maps open text sheets to buffers by index. A `.sublime-project` file contains the project definition. For another workspace format, open the buffers in Sublime, save the ones you need as `.txt` or `.md`, and add their folder in **Find Notes**.

Reopening the same workspace shows previously imported versions. Selecting one again counts it as skipped, including after its Inbox note was deleted. **Changed version** imports a separate note. Repeat detection uses the workspace's resolved path and a digest of the buffer text. Named buffers use the file path recorded by Sublime and its occurrence if repeated. Untitled buffers use their position in the buffer list. Moving the workspace or reordering untitled buffers can change which versions Markveil recognizes.

## What else Markveil does

Markveil is a native Linux desktop app built with GTK3 and WebKit2. It uses no Electron or Node runtime, starts from the terminal in about 170 ms, and bundles KaTeX math and Mermaid diagrams for offline rendering. It targets Linux desktops and does not include cloud sync, a vault graph, or a plugin marketplace.

- **Read, edit, and pick up where you left off.** Existing files open in Preview, new drafts open in Edit, and Split view edits beside a live preview with synced scrolling. Quitting saves a local session snapshot so your tabs, unsaved drafts, and unexported comments reopen next time. Drag the divider to resize the panes. Split view stacks them when the available width falls below 680 pixels.
- **Watch files as agents edit them.** Run `mdv -w PLAN.md` or press `Ctrl+Shift+W`. When an external tool or coding agent writes to the file on disk, Markveil reloads it and highlights the changed blocks. Use the pause icon to hold updates. The Watch menu includes **Follow changes** and **Last revision**.
- **Compare a whole round of edits.** Choose **Mark reviewed** in Watch or the **Review & Agent** menu. After several saves, choose **Since reviewed** in the Watch bar. You can also press `Ctrl+D` and select **Since reviewed** in the comparison dialog. Follow the section links to see changes, including deleted sections. If a new version arrives, choose **Refresh diff** when you’re ready. The checkpoint stays in memory until you mark another version, close the tab or change files.
- **Keep both versions when a file changes.** If you have unsaved edits, `Ctrl+R` offers **Compare**, **Cancel** or **Discard & reload**. Saving and ticking a task in Preview check for changes on disk even with Watch off. If another editor changed the file, use `Ctrl+Shift+S` to save a separate copy. To replace the external version deliberately, choose **Allow overwrite** and press `Ctrl+S`.
- **Add portable review comments.** Select text in Preview or Edit and press `Ctrl+Shift+M` to attach a comment tied to that section. Open a comment’s menu to **Resolve**, **Reopen**, edit or delete it. Clicking a quote jumps to its unique exact match. For missing or repeated quotes, select a distinct passage in Edit or Split and choose **Reattach**. Use the Comments menu to export a `<name>.review.md` file, copy all feedback or copy just the open comments. Opening the document loads the sidecar automatically. New exports use hidden Markdown comments to preserve each comment’s ID, creation time and source line when available. Keep these markers when editing feedback by hand so headings inside a comment stay together. Older sidecars still open, and clipboard copies omit the markers.
- **Compare revisions visually.** Press `Ctrl+D`, or run `mdv --git-diff FILE` or `mdv --diff FILE_A FILE_B`, to compare against a previous watched revision, `git HEAD`, or another file. Diffs show hunk counts, the nearest heading, and word-level changes in Unified or Side-by-Side view.
- **Browse coding-agent files.** Open the **Agents** sidebar to find and inspect global and project skills, rules, prompts, and configs for Claude, Codex, Gemini, Cursor, OpenCode, and Grok.
- **Ask a local coding agent.** Press `Ctrl+Shift+A` to run a locally installed CLI against the active document with built-in prompts or a custom question. Use **Presets** for a one-click query. In the question field, `Enter` sends and `Shift+Enter` inserts a line break. Drag the divider to give a long question or answer more space. Supported CLIs are `claude`, `codex`, `agy`, `cursor-agent`, `opencode`, `kimi`, `gemini`, `cline`, and `devin`.
- **Inspect document size and source files.** Open the **Context** sidebar to check word count, reading time, per-section token estimates, and broken local links. Markveil also opens JSON, JSONC, YAML, TOML, diffs, CSV, TSV, Mermaid diagrams, and common source code files with syntax highlighting and clickable `#L42` line links.

Opening a file from the file manager adds it to the running Studio. Reopening a file focuses its tab and preserves unsaved edits. Files with the same name show enough of their paths to tell them apart.

Press `Ctrl+Shift+T` or choose **Workspace → Reopen closed tab** to reopen a saved file or Inbox note at its previous view and position. Each window remembers up to 20 recently closed documents. Reopening reads the saved content and skips temporary clips, deleted documents and unsaved drafts. Use `mdv --new-window` to open an independent Studio.

## Watch and review demo

<!-- markveil:demo -->
In this 22-second recording of Markveil **v2.6.0**, the reviewer checks two edits side by side, marks the revision reviewed and opens a margin comment to resolve it. The pilot expands from 10% to 25% of readers and Sam takes the Friday handoff.

<p align="center">
  <a href="docs/demo/markveil-watch-review.mp4">
    <img src="docs/demo/markveil-watch-review.gif" alt="Watch highlights two saves. Since reviewed compares revisions 1 and 3 side by side. The reviewer marks revision 3 reviewed and resolves the numbered handoff comment." width="100%" />
  </a>
</p>

[Open the full recording (MP4)](docs/demo/markveil-watch-review.mp4)

1. Open a file with `mdv -w PLAN.md` and choose **Mark reviewed**.
2. Save a few edits in another editor. In Markveil, choose **Since reviewed**, then **Unified → Side by side**.
3. Choose **Mark reviewed** to set the new starting point. If an edit answers a comment, choose its number in the margin, then open its **⋮** menu in **Comments** and choose **Resolve**.

## Screenshots

<table>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/documents.png" alt="The pinned release plan and recent files sit beside shortcuts for resuming work and taking notes" width="100%" />
      <p><strong>Workspace.</strong> Pin a file, search Markveil or resume a group of parked documents.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/agentic-env-folio.png" alt="The Agents sidebar lists four environments beside a release review skill and its linked checklist" width="100%" />
      <p><strong>Agents.</strong> Filter project and global files by scope or type, then read a skill alongside its metadata.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/rose-pine-review-comments.png" alt="Two numbered comments and a resolved comment beside the highlighted passage in Rosé Pine" width="100%" />
      <p><strong>Comments.</strong> Choose a number in the margin to read a comment, resolve it from the menu or export the review as a <code>*.review.md</code> file.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/split-tokyo-night-editor.png" alt="Tokyo Night shows the Markdown source beside a live table and checklist, with the current line highlighted" width="100%" />
      <p><strong>Split view.</strong> Edit Markdown beside the live preview. Both panes scroll together.</p>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <img src="docs/screenshots/visual-diff-review.png" alt="Monokai highlights the changed pilot size, Friday handoff and deleted rollback section in a side-by-side comparison" width="100%" />
      <p><strong>Visual diffs.</strong> Compare the current file with a reviewed revision to catch changes across several saves.</p>
    </td>
    <td width="50%" valign="top">
      <img src="docs/screenshots/kanagawa-context.png" alt="In Kanagawa, Watch shows the current and reviewed revisions and Context flags the changed quote in Pilot feedback." width="100%" />
      <p><strong>Watch and Context.</strong> See which notes quote the document and notice when a passage changes.</p>
    </td>
  </tr>
</table>

## Installation

### 1. Install system packages

**Ubuntu / Debian:**

```bash
sudo apt install python3-venv python3-gi python3-gi-cairo gir1.2-gtk-3.0 gir1.2-webkit2-4.1 gir1.2-gtksource-3.0 librsvg2-common python3-pygments python3-markdown python3-yaml
```

**Fedora:**

```bash
sudo dnf install gtk3 webkit2gtk4.1 gtksourceview3 rsvg-pixbuf-loader python3-gobject python3-cairo python3-pygments python3-markdown python3-pyyaml
```

**Arch Linux:**

```bash
sudo pacman -S gtk3 webkit2gtk-4.1 gtksourceview3 librsvg python-gobject python-cairo python-pygments python-markdown python-yaml
```

On Arch Linux, you can also build a system package with the included [packaging/aur/PKGBUILD](packaging/aur/PKGBUILD):

```bash
cd packaging/aur && makepkg -si
```

### 2. Run `setup.sh`

```bash
git clone https://github.com/abbycantcode/Markveil.git
cd Markveil
bash setup.sh
```

`setup.sh` creates a local Python environment using `uv` or `python3 -m venv`. It installs the versions of Markdown, PyYAML, Pygments and aiohttp pinned in [requirements.txt](requirements.txt). This step needs network access unless the packages are already available. The Arch package uses distribution-managed Python dependencies.

The script verifies GTK3, WebKit2 and bundled offline assets, links `markveil`, `mdv`, `md-viewer`, and `md-viewer-clipboard` into `~/.local/bin/`, and installs desktop icons and launchers. On GNOME, it also binds `Super+Shift+M` to Clipboard Studio and binds `Super+V` to Clipboard History if that shortcut is free.

## Common commands

`markveil`, `mdv`, and `md-viewer` accept the same arguments.

```bash
# Open files in Studio tabs
mdv README.md docs/architecture.md

# Capture an Inbox note
mdv --quick-note

# Watch a file and jump to a heading or line
mdv -w --section "Rollout" PLAN.md
mdv -w --line 42 NOTES.md

# Open directly in Edit or Split view
mdv -e notes.md
mdv -s notes.md

# Compare against git HEAD or another file
mdv --git-diff README.md
mdv --diff PLAN.v1.md PLAN.v2.md

# Pipe command output into a rendered tab
git diff --stat | mdv -

# Open Clipboard History or Clipboard Studio
mdv --clipboard-history
mdv --clipboard --theme tokyo-night

# Select the Message Boards or Live Clipboard workspace
mdv --boards
mdv --live-clipboard
```

<details> <summary>All CLI flags</summary>

| Flag | Description |
| --- | --- |
| `files` | Files to open, or `-` to read Markdown from `stdin` |
| `-e`, `--edit` | Open in source editor view |
| `-s`, `--split` | Open the editor and live preview together |
| `-w`, `--watch` | Enable Watch mode with live reload and changed-block highlight |
| `-q`, `--quick` | Open in minimal reader mode |
| `--boards` | Select the Message Boards workspace in Studio |
| `--live-clipboard` | Select the Live Clipboard workspace in Studio |
| `--board COMMAND` | Manage boards, messages and connections without GTK. See `mdv --board --help` |
| `--quick-note` | Capture a multiline Inbox note |
| `--new-window` | Open a separate Studio window |
| `--readonly` | Disable editing and saving |
| `--clipboard` | Open system clipboard with HTML-to-Markdown conversion |
| `--clipboard-history` | Open the session clipboard history picker |
| `--clipboard-history-install-gnome` | Install the GNOME Wayland extension and enable capture at login |
| `--install-project-dock` | Install or update the Clipboard Projects dock on GNOME 46 |
| `--clipboard-history-shortcut` | Assign `Super+V` to History on GNOME if the shortcut is free |
| `--diff FILE_A FILE_B` | Compare two files in diff view |
| `--git-diff FILE` | Compare a working-tree file against `git HEAD` |
| `--line N` | Jump to 1-based line `N` on open |
| `--section NAME` | Jump to heading `NAME` on open |
| `--theme NAME` | Use `auto`, `folio`, `tokyo-night`, `catppuccin`, `monokai`, `nord`, `kanagawa` or `rose-pine` |
| `--version` | Print Markveil version and exit |

</details>

## Keyboard shortcuts

<details>
<summary>Application and editor shortcuts</summary>

| Action | Shortcut |
| --- | --- |
| Search files, boards, commands and themes | `Ctrl+K` |
| Jump to a heading or line | `Ctrl+K`, then `#` or `:` |
| Search available commands | `Ctrl+Shift+P` |
| Home and back to the current document | `Alt+Home`, then `Esc` |
| Documents, Message Boards, Live Clipboard | `Alt+1`, `Alt+2`, `Alt+3` |
| New tab | `Ctrl+N` |
| Open | `Ctrl+O` |
| Close tab | `Ctrl+W` |
| Reopen closed tab | `Ctrl+Shift+T` |
| Save | `Ctrl+S` |
| Save as | `Ctrl+Shift+S` |
| Cycle view: Preview, Split, Edit | `Ctrl+E` |
| Toggle split | `Ctrl+\` |
| Refresh | `Ctrl+R` |
| Toggle sidebar | `Ctrl+B` or `F9` |
| Find | `Ctrl+F` |
| Find Notes | `Ctrl+Shift+F` |
| Find and replace | `Ctrl+H` |
| Add review comment | `Ctrl+Shift+M` |
| Paste plain text in editor or text input | `Ctrl+V` or `Ctrl+Shift+V` |
| Open Clipboard Studio | `Ctrl+Shift+V` (outside editor and text inputs) |
| Toggle Watch mode | `Ctrl+Shift+W` |
| Choose what to compare | `Ctrl+D` |
| Ask local agent | `Ctrl+Shift+A` |
| Cycle theme | `Ctrl+T` |
| Print or export PDF | `Ctrl+P` |
| Zoom in, out, reset | `Ctrl++`, `Ctrl+-`, `Ctrl+0` |
| Link history | `Alt+Left`, `Alt+Right` |
| Switch tabs | `Ctrl+Tab`, `Ctrl+Shift+Tab` |
| Reorder a focused file in Documents | `Alt+Up`, `Alt+Down` |
| Copy file path | `Ctrl+Shift+C` |
| Shortcuts | `Ctrl+?` or `F1` |
| Quit | `Ctrl+Q` |
| Global Clipboard Studio on GNOME | `Super+Shift+M` |
| Global Clipboard History on GNOME | `Super+V` |

</details>

<details>
<summary>Optional Vim editing and preview navigation</summary>

Turn on **Vim editing** in **Menu, then Preferences**, and click **Apply**. In **Edit** or **Split** view, the status bar shows **NORMAL** for command mode and **INSERT** for typing. Press `i` to type and `Esc` to return to Normal mode. `Ctrl+S` and `Ctrl+F` work in both modes. Preview Vim navigation has its own toggle in Preferences.

**Normal mode in Editor:** `h`/`j`/`k`/`l` move, `w`/`b` jump words, `0`/`$` jump line edges, `gg`/`G` jump to top or bottom, `i`/`a`/`I`/`A`/`o`/`O` enter Insert mode, `x`/`dd`/`ciw` delete or change text, and `u` undoes.

**Preview navigation:** `j`/`k` scroll, `d`/`u` scroll half a page, `gg`/`G` jump to top or bottom, `[`/`]` jump headings, and `/` opens Find.

</details>

## Security

Markveil renders untrusted Markdown in a locked-down local WebKit2 view and limits what the agent file scanner reads:

- **Sanitized HTML and strict CSP.** Every render generates a fresh script nonce, blocks network requests from the page, strips dangerous HTML tags, event handlers, and script URLs, and runs Mermaid in strict mode.
- **Remote images blocked by default.** External `http:` and `https:` images stay blocked until you choose to load them, and external links open in your system browser.
- **Bounded agent scanning.** The Agents browser skips session logs, caches, databases, and credential or key files, caps directory depth at 4, and never reads config file bodies.

See [SECURITY.md](SECURITY.md) for full details and private vulnerability reporting.

## Agent skill

Coding agents such as Claude Code, Codex, OpenCode, Antigravity, and Cursor can load [skills/markveil/SKILL.md](skills/markveil/SKILL.md) to open plans in Watch mode, launch `--git-diff` reviews, pipe terminal output to `mdv -`, and apply `*.review.md` feedback files.

## Contributing

Contributions such as distro packaging, bug fixes, and accessibility improvements are welcome. See [CONTRIBUTING.md](CONTRIBUTING.md) for development setup and test commands.

## License

Markveil is released under the [MIT License](LICENSE). The bundled [Geist and Geist Mono](https://vercel.com/font) typefaces use the [SIL Open Font License](assets/vendor/geist/OFL.txt).
