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

Choose an environment and open **Recent sessions**. Environments with only history open their sessions directly. The history button beside Refresh lists every supported agent, including **ChatGPT · Open export…**. The same picker is available under **Agent environments** on Home.

**7D** shows the last seven days. Switch to **1D** for the last 24 hours or **1M** for the last 30 days. Markveil groups sessions by local date, newest activity first. Search by ID, folder, title or preview. Hover for the full ID and folder. Click a row or press Enter to resume, copy the ID or copy a command. Refresh to pick up changes made in another app.

<img src="screenshots/agentic-env-folio.png" alt="The Agents sidebar groups three recent Codex sessions by date beside a release review skill.">

Press `Ctrl+Shift+A` to ask an installed agent about the current document. Choose **Presets** or type your question. Press `Enter` to send and `Shift+Enter` for a new line. Drag the divider to make more room for an answer.

Markveil supports `claude`, `codex`, `agy`, `cursor-agent`, `opencode`, `kimi`, `gemini`, `cline` and `devin`. See the [agent skill](../skills/markveil/SKILL.md) for handling feedback and [Message Boards](message-boards.md) for posting progress.

### Session sources and resume options

The picker reads the selected history locally. It keeps previews in memory and leaves the source files in place. Previews can include sensitive prompts. Copying places the selected text on your system clipboard. Terminal launches use the saved working directory when available. If the project moved, copy the command and run it in the new folder.

| Environment | Default Linux history | Resume |
| --- | --- | --- |
| Codex | `~/.codex/state_*.sqlite` and `sessions/YYYY/MM/DD/*.jsonl` | [`codex resume ID`](https://github.com/openai/codex/blob/main/codex-rs/tui/src/cli.rs) or Codex Desktop |
| Claude Code | `~/.claude/projects/*/*.jsonl` | [`claude --resume ID`](https://code.claude.com/docs/en/cli-reference) |
| Antigravity CLI | `~/.gemini/antigravity-cli/` summaries and transcript logs | [`agy --conversation ID`](https://antigravity.google/docs/cli/reference/) |
| Antigravity | `~/.gemini/antigravity/` summaries and transcript logs | Markveil’s [desktop bridge](../scripts/notifications/README.md) |
| Hermes | `~/.hermes/state.db` | [`hermes --resume ID`](https://github.com/NousResearch/hermes-agent/blob/main/skills/autonomous-ai-agents/hermes-agent/references/cli-reference.md) |
| OpenCode | `~/.local/share/opencode/opencode.db` | [`opencode --session ID`](https://opencode.ai/docs/cli/) |
| Gemini CLI | `~/.gemini/tmp/*/chats/` | [`gemini --resume ID`](https://geminicli.com/docs/cli/session-management/) |
| Cursor | `~/.cursor/chats/` and `~/.cursor/projects/*/agent-transcripts/` | `cursor-agent --resume ID` for CLI chats. Copy the preview or ID for editor transcripts. |
| Grok | `~/.grok/sessions/*/*/summary.json` | `grok --resume ID` |
| Kimi Code | `~/.kimi-code/sessions/*/*/state.json` | [`kimi --session ID`](https://github.com/MoonshotAI/kimi-code/blob/main/docs/en/guides/sessions.md) |
| Cline | `~/.cline/data/db/sessions.db` | [`cline --id ID`](https://github.com/cline/cline/blob/main/docs/cli/cli-reference.mdx) |
| Devin | `~/.local/share/devin/cli/sessions.db` | `devin --resume ID` |
| T3 Code | `~/.t3/userdata/state*.sqlite` | Open the thread in the browser with the local T3 server running |
| ChatGPT | Select an extracted `conversations.json` or numbered JSON file up to 128 MiB from a [ChatGPT export](https://help.openai.com/en/articles/7260999-exporting-your-chatgpt-history-and-data) | **Open on chatgpt.com** uses the conversation ID and requires access to the original chat |

The picker respects `CODEX_HOME`, `CLAUDE_CONFIG_DIR`, `HERMES_HOME` and `XDG_DATA_HOME`. Store layouts vary by version. Missing titles and previews fall back to IDs. Scanning is offline. Opening a session can connect to the provider.
