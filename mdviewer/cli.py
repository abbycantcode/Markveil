"""Command-line argument parsing and application launcher for Markveil."""

from __future__ import annotations

import argparse
import re
import sys
from dataclasses import dataclass
from typing import TextIO

from mdviewer import __version__
from mdviewer.themes import THEME_ORDER, theme_preference

THEME_CHOICES = ("auto", *THEME_ORDER)


@dataclass
class LaunchOptions:
    """Parsed CLI launch configuration for Markveil."""

    files: list[str]
    stdin_text: str | None = None
    stdin_label: str = "stdin.md"
    mode: str = "preview"
    watch: bool = False
    quick: bool = False
    readonly: bool = False
    clipboard: bool = False
    diff_files: tuple[str, str] | None = None
    git_diff_file: str | None = None
    line: int | None = None
    section: str | None = None
    theme: str | None = None
    workspace: str = "documents"
    clipboard_history: bool = False
    clipboard_history_service: bool = False
    clipboard_history_attach: bool = False
    clipboard_history_shortcut: bool = False
    clipboard_history_install_gnome: bool = False
    clipboard_history_record: bool = False
    clipboard_history_draft: bool = False
    clipboard_history_converted: bool = False
    clipboard_project: str | None = None
    install_project_dock: bool = False
    quick_note: bool = False
    new_window: bool = False

    @property
    def shares_studio(self) -> bool:
        return not (self.new_window or self.quick or self.readonly or self.theme or self.clipboard
                    or self.clipboard_project or self.clipboard_history_draft or self.diff_files
                    or self.git_diff_file or self.stdin_text is not None)


def build_parser() -> argparse.ArgumentParser:
    """Create the argument parser for Markveil."""
    parser = argparse.ArgumentParser(
        prog="markveil",
        description="Markveil: native Markdown studio for Linux and local coding-agent workflows.",
        epilog="Use --boards for Message Boards or --board --help for the headless board commands.",
    )
    parser.add_argument(
        "files",
        nargs="*",
        help="Markdown or technical files to open, or '-' to read from stdin.",
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "-e",
        "--edit",
        action="store_true",
        help="Open directly in source editor mode.",
    )
    mode_group.add_argument(
        "-s",
        "--split",
        action="store_true",
        help="Open in side-by-side split edit/preview mode.",
    )

    parser.add_argument(
        "-w",
        "--watch",
        action="store_true",
        help="Enable Agent Watch Mode (highlight changed blocks on reload).",
    )
    parser.add_argument(
        "-q",
        "--quick",
        action="store_true",
        help="Open in minimal distraction-free reader mode.",
    )
    parser.add_argument("--new-window", action="store_true", help="Open a separate Studio window.")
    parser.add_argument("--quick-note", action="store_true",
                        help="Capture a note in the Inbox.")
    parser.add_argument(
        "--readonly",
        action="store_true",
        help="Open files in read-only mode (disable editing/saving).",
    )
    clipboard_group = parser.add_mutually_exclusive_group()
    clipboard_group.add_argument("--boards", action="store_const", dest="workspace", const="boards",
                                 help="Open Message Boards in Studio.")
    clipboard_group.add_argument("--live-clipboard", action="store_const", dest="workspace", const="clipboard",
                                 help="Open Live Clipboard in Studio.")
    clipboard_group.add_argument(
        "--clipboard",
        action="store_true",
        help="Open with current system clipboard contents (smart HTML-to-Markdown).",
    )
    clipboard_group.add_argument(
        "--clipboard-history",
        action="store_true",
        help="Open the clipboard history picker.",
    )
    clipboard_group.add_argument(
        "--clipboard-history-shortcut",
        action="store_true",
        help="Register Super+V for History on GNOME if the shortcut is free.",
    )
    clipboard_group.add_argument(
        "--clipboard-history-install-gnome",
        action="store_true",
        help="Install the GNOME Wayland extension and enable background capture at login.",
    )
    clipboard_group.add_argument(
        "--install-project-dock",
        action="store_true",
        help="Install the Clipboard Projects dock on GNOME.",
    )
    clipboard_group.add_argument("--clipboard-project", metavar="TOKEN", help=argparse.SUPPRESS)
    for flag in ("service", "record", "draft", "attach"):
        clipboard_group.add_argument(
            f"--clipboard-history-{flag}", action="store_true", help=argparse.SUPPRESS,
        )
    parser.add_argument("--clipboard-history-converted", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--diff",
        nargs=2,
        metavar=("FILE_A", "FILE_B"),
        help="Compare two files in diff view.",
    )
    parser.add_argument(
        "--git-diff",
        metavar="FILE",
        help="Compare a working-tree file against git HEAD.",
    )
    parser.add_argument(
        "--line",
        type=int,
        default=None,
        help="Jump to a 1-based line number on open.",
    )
    parser.add_argument(
        "--section",
        type=str,
        default=None,
        help="Jump to the specified heading/section on open.",
    )
    parser.add_argument(
        "--theme",
        type=theme_preference,
        choices=THEME_CHOICES,
        default=None,
        help="Override configured color theme.",
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"Markveil {__version__}",
    )
    return parser


def _safe_is_tty(stream: TextIO | None) -> bool:
    if stream is None:
        return True
    try:
        return bool(stream.isatty())
    except Exception:
        return True


def _safe_read_stream(stream: TextIO) -> str | None:
    try:
        return stream.read()
    except (OSError, ValueError):
        return None


def parse_args(
    argv: list[str],
    stdin_stream: TextIO | None = None,
) -> LaunchOptions:
    """Parse CLI arguments and optional piped stdin into LaunchOptions."""
    parser = build_parser()
    ns = parser.parse_args(argv)

    if ns.quick_note:
        if any(value != parser.get_default(key) for key, value in vars(ns).items()
               if key not in {"files", "quick_note"}) or ns.files:
            parser.error("--quick-note opens a standalone capture window and takes no other options")
        return LaunchOptions(files=[], quick_note=True)

    raw_files: list[str] = list(ns.files or [])
    read_explicit_stdin = "-" in raw_files
    files = [f for f in raw_files if f != "-"]

    stream = sys.stdin if stdin_stream is None else stdin_stream
    stdin_text: str | None = None

    history_command = any((
        ns.clipboard_history, ns.clipboard_history_service, ns.clipboard_history_attach, ns.clipboard_history_record,
        ns.clipboard_history_shortcut, ns.clipboard_history_install_gnome,
        ns.install_project_dock,
    ))
    if (history_command or ns.clipboard_history_draft) and (raw_files or ns.diff or ns.git_diff):
        parser.error("clipboard history commands cannot be combined with files or diffs")

    if ns.clipboard_project is not None:
        if not re.fullmatch(r"[0-9a-f]{32}", ns.clipboard_project):
            parser.error("invalid clipboard project token")
        if any((
            raw_files, ns.diff, ns.git_diff, ns.edit, ns.split, ns.watch,
            ns.readonly, ns.quick, ns.line is not None, ns.section is not None,
        )):
            parser.error("a clipboard project opens in its own editable Preview window")
    elif ns.clipboard_history_draft:
        # This private entry point receives text through a pipe, with no newline
        # normalization and no clipboard payload in the process arguments.
        limit = 1024 * 1024
        try:
            data = getattr(stream, "buffer", stream).read(limit + 1)
            if len(data) > limit:
                parser.error("clipboard draft exceeds 1 MiB")
            stdin_text = data.decode("utf-8") if isinstance(data, bytes) else data
            if "\0" in stdin_text:
                parser.error("invalid clipboard draft")
        except (OSError, UnicodeError, ValueError):
            parser.error("could not read clipboard draft")
    elif read_explicit_stdin:
        data = _safe_read_stream(stream)
        stdin_text = data if data is not None else ""
    elif (
        not files
        and not ns.clipboard
        and not ns.workspace
        and not history_command
        and not ns.diff
        and not ns.git_diff
        and not _safe_is_tty(stream)
    ):
        data = _safe_read_stream(stream)
        if data:
            stdin_text = data

    mode = "preview"
    if ns.edit:
        mode = "edit"
    elif ns.split:
        mode = "split"

    diff_files = (ns.diff[0], ns.diff[1]) if ns.diff else None

    return LaunchOptions(
        files=files,
        new_window=ns.new_window,
        stdin_text=stdin_text,
        stdin_label="stdin.md",
        mode=mode,
        watch=bool(ns.watch),
        quick=bool(ns.quick),
        readonly=bool(ns.readonly),
        clipboard=bool(ns.clipboard),
        diff_files=diff_files,
        git_diff_file=ns.git_diff,
        line=ns.line,
        section=ns.section,
        theme=ns.theme,
        workspace=ns.workspace or "documents",
        clipboard_history=ns.clipboard_history,
        clipboard_history_service=ns.clipboard_history_service,
        clipboard_history_attach=ns.clipboard_history_attach,
        clipboard_history_shortcut=ns.clipboard_history_shortcut,
        clipboard_history_install_gnome=ns.clipboard_history_install_gnome,
        clipboard_history_record=ns.clipboard_history_record,
        clipboard_history_draft=ns.clipboard_history_draft,
        clipboard_history_converted=ns.clipboard_history_converted,
        clipboard_project=ns.clipboard_project,
        install_project_dock=ns.install_project_dock,
    )


def main(argv: list[str] | None = None) -> int:
    """Entry point for Markveil CLI."""
    full_argv = sys.argv if argv is None else argv
    prog = full_argv[0] if full_argv else "markveil"
    if full_argv[1:2] == ["--board"]:
        from mdviewer.board_cli import main as boards_main

        return boards_main(full_argv[2:])
    options = parse_args(full_argv[1:])

    if options.quick_note:
        from mdviewer.quick_note import run_quick_note

        return run_quick_note(prog)

    if options.install_project_dock or options.clipboard_history_install_gnome:
        from gi.repository import GLib

        from mdviewer.history_gnome_setup import install_gnome_clipboard

        component = (
            "GNOME Clipboard Projects dock" if options.install_project_dock
            else "GNOME clipboard extension"
        )
        try:
            if options.install_project_dock:
                install_gnome_clipboard(projects_only=True)
            else:
                install_gnome_clipboard()
        except (OSError, RuntimeError, GLib.Error) as exc:
            print(f"Could not install the {component}: {exc}", file=sys.stderr)
            return 1
        print(f"{component} installed. Sign out of GNOME and back in to load it.")
        return 0

    if options.clipboard_history_shortcut:
        from mdviewer.history_shortcut import set_gnome_shortcut

        result = set_gnome_shortcut()
        print(result.message, file=sys.stdout if result.registered else sys.stderr)
        return int(not result.registered)

    if (options.clipboard_history or options.clipboard_history_service
            or options.clipboard_history_record or options.clipboard_history_attach):
        from mdviewer.history_app import run_picker

        return run_picker(
            service=options.clipboard_history_service, attach=options.clipboard_history_attach,
            record=options.clipboard_history_record,
        )

    from mdviewer.app import MarkdownViewerApp

    app = MarkdownViewerApp(launch_options=options, share_files=options.shares_studio)
    return int(app.run(full_argv if options.shares_studio else [prog]))
