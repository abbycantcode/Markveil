# <img src="assets/icons/markveil.svg" width="36" alt=""> Markveil

Markveil is a Linux clipboard manager and Markdown editor with project message boards. Share a table from your clipboard history with a teammate or coding agent, or collect quotes in a note as you copy them.

[Quick start](#quick-start) · [Documentation](docs/README.md) · [Releases](https://github.com/abbycantcode/Markveil/releases/latest)

<a href="docs/demo/markveil-clipboard-boards.mp4">
  <img src="docs/demo/markveil-clipboard-boards.gif" alt="Filter Live Clipboard to tables, copy the pilot timings, reply to Sam on the Search rollout board and see the completed reply in Team activity." width="100%">
</a>

<!-- markveil:demo -->
[Watch the 22-second demo](docs/demo/markveil-clipboard-boards.mp4) · Markveil v2.7.0

## Quick start

1. Install the [Linux dependencies](docs/install.md#system-packages). On Arch, you can use the [release package](docs/install.md#arch-package) and skip step 2.
2. Install Markveil for your account.

   ```bash
   git clone https://github.com/abbycantcode/Markveil.git
   cd Markveil
   bash setup.sh
   ```

3. Run `mdv --live-clipboard` and [enable history](docs/clipboard.md#enable-capture) on X11 or GNOME 46 Wayland.
4. Copy two snippets. Search for the first in Live Clipboard and press `Enter` to copy it again.
5. Press `Alt+2` for Message Boards. Create a board with **+**, paste with `Ctrl+V` and send with `Ctrl+Enter`.

History is off by default and clears at sign-out. On any desktop, you can open the current clip with `mdv --clipboard` without enabling history.

## Documentation

[Clipboard projects](docs/clipboard.md#record-a-project) · [Message Boards](docs/message-boards.md) · [Notes](docs/notes.md) · [Markdown and offline previews](docs/documents.md) · [Commands and shortcuts](docs/usage.md)

## Get involved

Star [Markveil on GitHub](https://github.com/abbycantcode/Markveil) to help others find it. [Report a bug](https://github.com/abbycantcode/Markveil/issues/new) or [contribute a fix](CONTRIBUTING.md). Please [report security issues privately](SECURITY.md).

[MIT license](LICENSE) · [Geist font license](assets/vendor/geist/OFL.txt)
