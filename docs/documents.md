# Documents

Press `Alt+1` to return to Documents. Run `mdv README.md` to open a file in Preview or `mdv -s README.md` to edit beside it. Markveil bundles KaTeX and Mermaid so math and diagrams render offline.

<img src="screenshots/folio-studio.png" alt="A Markdown plan in Folio with an outline, a Mermaid diagram and an interactive checklist.">

## Open and edit files

New drafts open in Edit. Press `Ctrl+E` to cycle through Preview, Split and Edit. In Split, the source and preview scroll together. Drag the divider to change the proportions. The panes stack below 680 pixels.

<img src="screenshots/split-tokyo-night-editor.png" alt="Tokyo Night shows the source of a table and checklist beside the rendered Markdown.">

Files you open from a file manager join the running window. Opening the same file again focuses its tab and keeps unsaved edits. Paths distinguish files with the same name. Run `mdv --new-window` for a separate window.

Markveil also opens JSON, JSONC, YAML, TOML, CSV, TSV, diffs, Mermaid and common source files. Use a link ending in `#L42` to jump to line 42. Open **Context** for word count, reading time, token estimates by section and broken local links.

## Resume work

Press `Alt+Home` to see recent files, agent environments and note shortcuts. Pin a file to keep it at the top. Press `Esc` to return.

<img src="screenshots/documents.png" alt="Home lists the pinned release plan above recent files and offers shortcuts to notes and saved work.">

Quitting saves tabs, unsaved drafts and unexported review comments locally. To reopen a closed file or Inbox note, press `Ctrl+Shift+T`. Each window remembers up to 20 closed documents and restores their view and position. Reopening reads the saved content and skips temporary clips, deleted documents and unsaved drafts.

To put a group of tabs aside, choose **Workspace → Park documents…**. Select the tabs, name the group and add a reminder under **Next step**. Markveil saves pending file edits and comments before closing the tabs. Choose **Resume work…** on Home or in the Workspace menu to reopen them at the saved cursor. If a file has disappeared, Markveil puts recoverable edits and comments in a draft.

## Watch a file

Run `mdv -w PLAN.md` or press `Ctrl+Shift+W` to follow another editor's saves. Watch reloads clean files and highlights changed blocks. Pause updates with the pause button. The Watch menu includes **Follow changes** and **Last revision**.

<img src="screenshots/kanagawa-context.png" alt="Watch shows two revision numbers and Context flags a changed quotation in Pilot feedback.">

If you have unsaved edits, `Ctrl+R` offers **Compare**, **Cancel** or **Discard & reload**. Saving or ticking a task in Preview checks for external changes even with Watch off. Press `Ctrl+Shift+S` to keep a separate copy. To replace the version on disk, choose **Allow overwrite** and press `Ctrl+S`.

## Compare revisions

Choose **Mark reviewed** before another round of changes. After several saves, choose **Since reviewed** to see the combined changes. Section links include deleted sections. Choose **Refresh diff** to include a newer save. The checkpoint lasts until you mark another revision, close the tab or switch files in that tab.

Press `Ctrl+D` to choose a comparison. You can also run `mdv --git-diff README.md` to compare with Git HEAD or `mdv --diff old.md new.md` to compare two files. Unified and side-by-side views show the nearest heading, change counts and individual words that changed.

<img src="screenshots/visual-diff-review.png" alt="A side-by-side comparison in Monokai shows a larger pilot group and a deleted rollback section.">

## Leave a review comment

Select text in Preview or Edit and press `Ctrl+Shift+M`. Click a numbered margin marker to open its comment, or click a quote to jump to its unique match. If the quote changed or occurs twice, select a distinct passage in Edit or Split and choose **Reattach**. The comment menu also lets you edit, resolve, reopen or delete it.

<img src="screenshots/rose-pine-review-comments.png" alt="Two open comments and one resolved comment beside a highlighted passage in Rosé Pine.">

Use the Comments menu to copy open feedback, copy all feedback or export a `<name>.review.md` file. Markveil loads this file when you reopen the document. Keep the hidden Markdown markers if you edit the export. They preserve IDs, timestamps, available source lines and headings inside feedback. Older exports still open. Clipboard copies omit these markers.

## Work with a coding agent

Open **Agents** to browse global and project skills, rules, prompts and configuration files for Claude, Codex, Gemini, Cursor, OpenCode and Grok.

<img src="screenshots/agentic-env-folio.png" alt="The Agents sidebar lists four environments beside a release review skill and its linked checklist.">

Press `Ctrl+Shift+A` to ask an installed agent about the current document. Choose **Presets** or type your question. Press `Enter` to send and `Shift+Enter` for a new line. Drag the divider to make more room for an answer.

Markveil supports `claude`, `codex`, `agy`, `cursor-agent`, `opencode`, `kimi`, `gemini`, `cline` and `devin`. See the [agent skill](../skills/markveil/SKILL.md) for handling feedback and [Message Boards](message-boards.md) for posting progress.
