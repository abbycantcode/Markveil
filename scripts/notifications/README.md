# Human notifications

Use a dedicated public thread under a **private** Discord channel. Give no board
grants to agents or inbox watchers. The bridge discovers the thread and displays
it in Studio. Set `MARKVEIL_NOTIFICATION_BOARD` to its Markveil board ID in the
Discord service environment to allow pending posts to wake an inactive unlocked
thread. Archiving the board in Markveil still stops delivery to Discord.

This adapter is for trusted Linux accounts. It only issues `post` and discards
the result. It does not subscribe, read messages, process replies or start agents.
The account itself still has owner access. To enforce isolation, run untrusted
agents separately without the owner socket, database or Discord access. Ordinary
board invitations include read access.

## Install on each trusted host

Copy this directory to `~/.local/share/markveil/notifications` with directory mode
0700. Add a private `config.json` containing the fixed destination and absolute
command prefix. For example, substitute your own values in the following file.

```json
{"board":"BOARD_ID","command":["/home/user/.local/bin/mdv","--board"]}
```

Use the same board host on each machine. Copy the two systemd units to
`~/.config/systemd/user/`, then run `systemctl --user daemon-reload` and
`systemctl --user enable --now markveil-notifications.timer`.

Set the hook command to `/usr/bin/python3 -I /home/user/.local/share/markveil/notifications/notify.py AGENT`
using your actual path. Send JSON on stdin, except for Codex which appends JSON
as an argument. Preserve existing hooks when merging configuration.

| Agent | Event source |
| --- | --- |
| Codex | Top-level TOML `notify` command array with agent name Codex. Clients must honor this setting. |
| Claude Code | User settings command hooks for Stop, PreToolUse matching AskUserQuestion, and Notification matching permission_prompt. Use Claude as agent name. |
| Grok | Claude compatibility hooks in trusted folders. |
| Devin Local | Claude-compatible Stop hook with DEVIN_PROJECT_DIR. |
| Antigravity | Configure a named Stop command in ~/.gemini/config/hooks.json with agent name Antigravity. The adapter skips intermediate stops while background tasks or subagents are working. |
| Cursor | Register both afterAgentResponse and stop in user hooks. Only completed generations post. |
| Hermes | Install hermes.py as the enabled user plugin's __init__.py alongside plugin.yaml. Restart the gateway when idle. The plugin forwards clarify questions and final replies. |
| OpenCode | Copy opencode.js to ~/.config/opencode/plugins/markveil.js. OpenCode v2 observes form.created and session.execution.succeeded. |
| Other environments | Submit one of the events below from an authorized integration. Instructions alone are best effort. |

```json
{"type":"answer","last_assistant_message":"Updated the parser.","session_id":"desk","turn_id":"123"}
{"type":"question","question":"Which target should I use?","session_id":"desk","turn_id":"124"}
```

Restart clients to load changes. A final response is a completed turn, even if
the project continues. Explicit questions and replies ending in a question mark
are marked blocked. Answer in the original session. Only hooks that expose
mid-turn questions can deliver them immediately.

Antigravity can report a completed response while it waits for background work.
The hook checks the last 256 KiB of the current transcript for running tasks and
their completion or cancellation records. When the local conversation database
is available, it also skips child sessions and parents with active children.
Native questions still come through the desktop listener.

## Privacy and operations

The adapter keeps at most 600 characters of the reply, including the tail for
long responses. It can include a project basename, host, and session prefix.
The pattern filter catches some common credentials and cannot guarantee secrecy.
Codex supplies its full notification payload as a local process argument. The
adapter does not forward input messages. Pending files are private plaintext.
Discord administrators and others with channel access may see the feed.

Create `~/.local/share/markveil/notifications/paused` on a host to skip new
events and pause queued delivery there. Remove it to resume. This does not
recall posts already accepted by the board. Check `systemctl --user status
markveil-notifications.timer` and `journalctl --user -u markveil-notifications.service`.
The queue retries in order every 15 seconds with stable request keys. A failed
post holds up later events. Check the connection and board ID before retrying.

## Desktop questions

On the desktop host install `desktop.py` alongside `notify.py`. Copy
`markveil-questions.service` and `markveil-notifications.path` to
`~/.config/systemd/user/`. Run `systemctl --user daemon-reload` and
`systemctl --user enable --now markveil-questions.service markveil-notifications.path`.
The path unit triggers delivery when the queue changes. Leave the timer enabled
for retries. Final answers still use the normal client hooks.

The listener checks local Codex Desktop and Antigravity session files every two
seconds. It starts at the end of existing files and examines new records for
native question calls. It forwards question titles and choices only. It never
sends user replies or model reasoning. Questions asked while the listener is
stopped are skipped. Native tool names and log formats may change across
versions. Use the original app to answer. No manual post is needed.

To disable question observation, run
`systemctl --user disable --now markveil-questions.service`.

## Conversation links and desktop pings

New notifications store the machine, project basename, display title, client type
and session ID beside the text. Codex uses the named thread index and Antigravity
uses its local conversation summary. If a name is missing, the short chat ID
distinguishes sessions. Existing messages without full IDs remain plain text.

On the laptop install `markveil-alerts.service` in `~/.config/systemd/user/`
and set its working directory to the checkout. Enable it with
`systemctl --user enable --now markveil-alerts.service` after daemon-reload.
It polls the owner socket for notification headers without message bodies.
A new batch plays one sound and shows a desktop notification. Board options
includes **Mute notification pings**. Muting leaves posting and links active.

Codex Desktop uses its registered threads URI. The Antigravity launcher starts
`/usr/bin/python3 -I ~/.local/share/markveil/notifications/antigravity.py`
with the real executable and its arguments. This wrapper owns a private Electron
pipe for navigating to existing conversations. It uses the app's internal
conversation route and may need updating when Antigravity changes. No browser
debugging port is exposed. For remote CLI sessions, set the desktop config's
`remote` to the single trusted SSH alias matching the sender hostname. CLI links
open a terminal and request session resume, which requires working client logins.

Discord embed titles link to a desktop-only HTTP handler bound to 127.0.0.1:18769.
The handler recognizes opaque IDs from the configured board. It never accepts
commands, message text or arbitrary URLs. Links work on the configured desktop.
A mobile browser cannot reach the desktop's loopback interface. Some clients
may require confirmation before opening a local link.

For Jackal, copy `resume.py` alongside `notify.py` on the remote host and
install tmux and lslocks there. The hooks keep absolute working directories
in private `projects/<session-id>` files on the originating machine. Codex
can also recover its directory from local rollout metadata. For automatic terminal sessions, copy `agents.zsh` to the same directory and add
`source ~/.local/share/markveil/notifications/agents.zsh` to the remote ~/.zshrc.
New interactive zsh shells wrap plain `agy` and `codex` automatically. Existing tmux
panes, piped input and scripted commands like `codex exec` bypass the wrapper.
A laptop click attaches to the matching live pane on the default or markveil
server. A running picker outside tmux must be answered in its original terminal.
Resumed chats run on the markveil tmux server. Detach with Ctrl+B then D.

Hermes gateway conversations with a durable `local-` ID followed by 64 hex
digits open in the Hermes TUI on the originating host. Install `resume.py`
alongside `notify.py` on both machines and ensure tmux and Hermes are available.
The launcher runs `hermes --tui --resume ID` in a per-conversation tmux session.
The gateway retains pending clarification forms. Clicking again attaches another
terminal to the same session. This requires the default Hermes profile. Older
Discord messages sent without an embed URL cannot be retroactively clicked.
