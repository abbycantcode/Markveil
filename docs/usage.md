# Commands and shortcuts

`mdv`, `markveil` and `md-viewer` accept the same arguments. In the [source checkout](install.md#install-from-source), use `./mdv`. Run `mdv --help` for options or `mdv --board --help` for [board commands](message-boards.md#use-the-terminal).

## Switch workspaces

| Workspace | Shortcut | Command |
| --- | --- | --- |
| [Live Clipboard](clipboard.md) | `Alt+3` | `mdv --live-clipboard` |
| [Message Boards](message-boards.md) | `Alt+2` | `mdv --boards` |
| [Documents](documents.md) | `Alt+1` | `mdv README.md` |

In a narrow window, click the Markveil logo to choose a workspace. Switching keeps your tabs and unsent board replies. `Ctrl+W` in either tool returns to Documents.

Open **Agents → Recent sessions** inside an environment to [find and resume a conversation](documents.md#session-sources-and-resume-options).

## Examples

```bash
mdv --clipboard-history
mdv --clipboard --theme tokyo-night
mdv --quick-note
mdv README.md docs/usage.md
mdv -e notes.md
mdv -s notes.md
mdv -w --section "Quick start" README.md
mdv -w --line 42 README.md
mdv --git-diff README.md
mdv --diff old.md new.md
git diff --stat | mdv -
```

## Command-line options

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
| `--version` | Print the Markveil version and exit |

## Keyboard shortcuts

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
| Cycle through Preview, Split and Edit | `Ctrl+E` |
| Toggle split | `Ctrl+\` |
| Refresh | `Ctrl+R` |
| Toggle sidebar | `Ctrl+B` or `F9` |
| Find | `Ctrl+F` |
| Find Notes | `Ctrl+Shift+F` |
| Find and replace | `Ctrl+H` |
| Add review comment | `Ctrl+Shift+M` |
| Paste plain text in an editable field in Documents | `Ctrl+V` or `Ctrl+Shift+V` |
| Open Clipboard Studio | `Ctrl+Shift+V` on Home or in Documents outside text inputs |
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
| Global Clipboard History on GNOME, if assigned | `Super+V` |

## Vim keys

Enable **Vim editing** in Preferences and choose **Apply**. In Edit or Split, the status bar shows **NORMAL** or **INSERT**. Press `i` to type and `Esc` to return to Normal. `Ctrl+S` and `Ctrl+F` work in both modes. Enable preview navigation separately in Preferences.

| Action | Editor in Normal mode | Preview |
| --- | --- | --- |
| Move | `h`, `j`, `k`, `l` | `j`, `k` |
| Jump by word | `w`, `b` | |
| Scroll half a page | | `d`, `u` |
| Start or end of document | `gg`, `G` | `gg`, `G` |
| Start or end of line | `0`, `$` | |
| Insert | `i`, `a`, `I`, `A`, `o`, `O` | |
| Delete a character or line, change a word | `x`, `dd`, `ciw` | |
| Undo | `u` | |
| Previous or next heading | | `[`, `]` |
| Find | `Ctrl+F` | `/` |
