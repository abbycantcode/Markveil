"""Document sidebar with Outline, Context Inspector, Review Comments, and Agentic Env tabs."""

from __future__ import annotations

from dataclasses import replace
from html import escape
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")

from gi.repository import GLib, Gtk, Pango  # noqa: E402

from mdviewer.clipboard import write_clipboard_text  # noqa: E402
from mdviewer.context_inspector import DocumentContextReport, SectionStats  # noqa: E402
from mdviewer.env_browser import AgenticEnvBrowser  # noqa: E402
from mdviewer.markdown_engine import HeadingItem  # noqa: E402
from mdviewer.review_comments import (  # noqa: E402
    ReviewComment,
    default_review_path,
    export_markdown,
)


def _format_bytes(size: int) -> str:
    if size < 1024:
        return f"{size} B"
    if size < 1024 * 1024:
        return f"{size / 1024:.1f} KB"
    return f"{size / (1024 * 1024):.2f} MB"


class DocumentSidebar(Gtk.Box):
    """Four-tab document sidebar: Outline, Context Inspector, Review Comments, and Agentic Env."""

    def __init__(
        self,
        *,
        on_new_document: Callable[[], None] | None = None,
        on_heading_clicked: Callable[[HeadingItem], None] | None = None,
        on_section_clicked: Callable[[SectionStats], None] | None = None,
        on_add_comment: Callable[[], None] | None = None,
        on_comment_clicked: Callable[[ReviewComment], None] | None = None,
        on_edit_comment: Callable[[ReviewComment], None] | None = None,
        on_delete_comment: Callable[[str], None] | None = None,
        on_comments_exported: Callable[[str], None] | None = None,
        on_open_agentic_file: Callable[[str], None] | None = None,
        on_tab_changed: Callable[[str], None] | None = None,
        on_status_message: Callable[[str], None] | None = None,
        project_root: str | Path | None = None,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.get_style_context().add_class("mdv-sidebar")
        self.set_size_request(210, -1)

        self._on_heading_clicked = on_heading_clicked
        self._on_section_clicked = on_section_clicked
        self._on_add_comment = on_add_comment
        self._on_comment_clicked = on_comment_clicked
        self._on_edit_comment = on_edit_comment
        self._on_delete_comment = on_delete_comment
        self._on_comments_exported = on_comments_exported
        self._on_open_agentic_file = on_open_agentic_file
        self._on_tab_changed = on_tab_changed
        self._on_status_message = on_status_message

        self._current_file: str | None = None
        self._current_comments: list[ReviewComment] = []
        self._outline_rows: dict[str, Gtk.TreeIter] = {}
        self._shown_headings: list[HeadingItem] | None = None
        self._shown_report: DocumentContextReport | None = None
        self._get_report: Callable[[], DocumentContextReport | None] | None = None
        self._active_slug: str = ""

        self._context_sibling_buttons: list[Gtk.Button] = []
        self._agentic_context_card: Gtk.Box | None = None

        heading = Gtk.Box(spacing=6)
        heading.get_style_context().add_class("rail-heading")
        section = Gtk.Label(label="Open documents", xalign=0)
        section.get_style_context().add_class("rail-title")
        heading.pack_start(section, True, True, 0)
        if on_new_document:
            new = Gtk.Button.new_from_icon_name("list-add-symbolic", Gtk.IconSize.MENU)
            new.set_tooltip_text("New document (Ctrl+N)")
            new.get_accessible().set_name("New document")
            new.connect("clicked", lambda _button: on_new_document())
            heading.pack_end(new, False, False, 0)
        self.pack_start(heading, False, False, 0)
        self.documents = Gtk.ListBox()
        self.documents.get_style_context().add_class("open-documents")
        self.documents.set_selection_mode(Gtk.SelectionMode.SINGLE)
        files = Gtk.ScrolledWindow()
        files.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        files.set_max_content_height(170)
        files.set_propagate_natural_height(True)
        files.add(self.documents)
        self.pack_start(files, False, False, 0)

        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.NONE)
        self.stack.connect("notify::visible-child-name", self._handle_stack_changed)

        self.switcher = Gtk.StackSwitcher()
        self.switcher.set_stack(self.stack)
        self.switcher.set_homogeneous(False)
        self.switcher.set_spacing(2)
        self.switcher.get_style_context().add_class("sidebar-tabs")
        self.pack_start(self.switcher, False, False, 0)

        # Build the 4 tabs
        self._build_outline_tab()
        self._build_context_tab()
        self._build_comments_tab()
        self.env_browser = AgenticEnvBrowser(
            on_open_agentic_file, project_root=project_root, compact=True
        )
        self.stack.add_titled(self.env_browser, "env", "Agents")

        self.pack_start(self.stack, True, True, 0)
        # GtkStackSwitcher creates its final labels when each page becomes visible.
        self.stack.show_all()
        for button, icon in zip(self.switcher.get_children(), (
            "view-list-bullet-symbolic", "markveil-context-symbolic",
            "markveil-comments-symbolic", "utilities-terminal-symbolic",
        )):
            button.set_hexpand(True)
            label = button.get_child()
            if not isinstance(label, Gtk.Label):
                continue
            name = label.get_text()
            button.remove(label)
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
            content.add(Gtk.Image.new_from_icon_name(icon, Gtk.IconSize.MENU))
            content.add(label)
            button.add(content)
            button.get_accessible().set_name("Agent environments" if name == "Agents" else name)
            if name == "Agents":
                button.set_tooltip_text("Browse agent environments")

    # ------------------------------------------------------------------
    # Tab Builders
    # ------------------------------------------------------------------
    def _build_outline_tab(self) -> None:
        scrolled = Gtk.ScrolledWindow(margin_start=10, margin_end=10)
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        # One pair of cell renderers serves the entire outline. Large documents
        # can scroll directly to any heading without allocating per-row widgets.
        self._outline_list = Gtk.TreeView(headers_visible=False, activate_on_single_click=True)
        self._outline_list.get_style_context().add_class("document-outline")
        self._outline_list.get_accessible().set_name("Document outline")
        label = Gtk.CellRendererText(ellipsize=Pango.EllipsizeMode.END, ypad=6)
        title = Gtk.TreeViewColumn("Heading", label, text=0, xpad=1, weight=2)
        title.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        title.set_expand(True)
        self._outline_list.append_column(title)
        copy = Gtk.CellRendererPixbuf(icon_name="markveil-link-symbolic", xalign=0.5)
        self._copy_column = Gtk.TreeViewColumn("Copy heading link", copy)
        self._copy_column.set_sizing(Gtk.TreeViewColumnSizing.FIXED)
        self._copy_column.set_fixed_width(30)
        self._outline_list.append_column(self._copy_column)
        self._outline_list.set_fixed_height_mode(True)
        self._outline_list.set_tooltip_column(3)
        self._outline_list.connect("row-activated", self._handle_outline_activated)
        scrolled.add(self._outline_list)
        self._outline_content = Gtk.Stack()
        self._outline_content.add_named(scrolled, "headings")
        empty = Gtk.Label(label="Headings will appear here", valign=Gtk.Align.START,
                          margin_top=20)
        empty.get_style_context().add_class("muted-label")
        self._outline_content.add_named(empty, "empty")
        self.stack.add_titled(self._outline_content, "outline", "Outline")

    def _build_context_tab(self) -> None:
        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._context_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._context_refresh_id = 0
        self._context_box.connect("map", self._show_context)
        self._context_box.connect("unmap", self._cancel_context_refresh)
        self._context_box.set_margin_top(6)
        self._context_box.set_margin_bottom(10)
        scrolled.add(self._context_box)

        self.stack.add_titled(scrolled, "context", "Context")

    def _build_comments_tab(self) -> None:
        outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        self._comments_count_label = Gtk.Label(xalign=0, margin_start=12)
        self._comments_count_label.get_style_context().add_class("sidebar-section-title")
        self._comments_count_label.set_no_show_all(True)

        actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        actions.set_margin_top(8)
        actions.set_margin_start(12)
        actions.set_margin_end(12)

        self._add_comment_btn = Gtk.Button(label="Add")
        self._add_comment_btn.get_style_context().add_class("sidebar-primary-btn")
        self._add_comment_btn.set_tooltip_text("Add review comment (Ctrl+Shift+M)")
        self._add_comment_btn.connect("clicked", self._handle_add_comment)
        actions.pack_start(self._add_comment_btn, False, False, 0)

        self._export_review_btn = Gtk.Button(label="Export…")
        self._export_review_btn.get_style_context().add_class("sidebar-action-btn")
        self._export_review_btn.set_tooltip_text("Export Review Comments as Markdown file")
        self._export_review_btn.set_sensitive(False)
        self._export_review_btn.connect("clicked", self._handle_export_review)
        actions.pack_end(self._export_review_btn, False, False, 0)

        self._copy_review_btn = Gtk.Button(label="Copy")
        self._copy_review_btn.get_style_context().add_class("sidebar-action-btn")
        self._copy_review_btn.set_tooltip_text("Copy Review Markdown to clipboard")
        self._copy_review_btn.set_sensitive(False)
        self._copy_review_btn.connect("clicked", self._handle_copy_review)
        actions.pack_end(self._copy_review_btn, False, False, 0)

        outer.pack_start(actions, False, False, 0)
        outer.pack_start(self._comments_count_label, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)

        self._comments_list = Gtk.ListBox()
        self._comments_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self._comments_list.set_activate_on_single_click(True)
        self._comments_list.connect("row-activated", self._handle_comment_row_activated)

        self._comments_empty_lbl = Gtk.Label(
            label="Select text and press Ctrl+Shift+M to add a comment.",
            valign=Gtk.Align.START, max_width_chars=24,
        )
        self._comments_empty_lbl.get_style_context().add_class("muted-label")
        self._comments_empty_lbl.set_margin_top(10)
        self._comments_empty_lbl.set_margin_start(6)
        self._comments_empty_lbl.set_line_wrap(True)
        self._comments_empty_lbl.set_xalign(0.0)
        self._comments_list.set_placeholder(self._comments_empty_lbl)
        self._comments_empty_lbl.show()

        scrolled.add(self._comments_list)
        outer.pack_start(scrolled, True, True, 0)

        self.stack.add_titled(outer, "comments", "Comments")

    # ------------------------------------------------------------------
    # Tab Selection API
    # ------------------------------------------------------------------
    def set_active_tab(self, tab_name: str) -> None:
        if tab_name in ("outline", "context", "comments", "env"):
            self.stack.set_visible_child_name(tab_name)

    def get_active_tab(self) -> str:
        return self.stack.get_visible_child_name() or "outline"

    def _handle_stack_changed(self, stack: Gtk.Stack, _pspec: object) -> None:
        name = stack.get_visible_child_name()
        if name and self._on_tab_changed:
            self._on_tab_changed(name)

    # ------------------------------------------------------------------
    # Outline Updates
    # ------------------------------------------------------------------
    def update_outline(
        self, headings: list[HeadingItem], file_path: str | None = None
    ) -> None:
        self._current_file = file_path
        if headings == self._shown_headings:
            return
        self._shown_headings = headings
        self._outline_rows.clear()
        model = Gtk.ListStore(str, int, int, str)
        for heading in headings:
            row = model.append((
                heading.text, 6 + 10 * (heading.level - 1),
                Pango.Weight.BOLD if heading.level == 1 else Pango.Weight.NORMAL,
                escape(f"H{heading.level}: {heading.text} (line {heading.line})"),
            ))
            self._outline_rows.setdefault(heading.slug, row)
        self._outline_list.set_model(model)
        self._select_active_heading()
        self._outline_content.set_visible_child_name("headings" if headings else "empty")

    def set_active_heading(self, slug: str) -> None:
        slug = slug or ""
        if slug == self._active_slug:
            return
        self._active_slug = slug
        self._select_active_heading()

    def _select_active_heading(self) -> None:
        selection = self._outline_list.get_selection()
        active = self._outline_rows.get(self._active_slug)
        if active is not None:
            selection.select_iter(active)
        else:
            selection.unselect_all()

    def _handle_outline_activated(self, _tree, path, column) -> None:
        if not self._shown_headings:
            return
        heading = self._shown_headings[path.get_indices()[0]]
        if column != self._copy_column:
            if self._on_heading_clicked:
                self._on_heading_clicked(heading)
            return
        self._select_active_heading()
        prefix = Path(self._current_file).name if self._current_file else ""
        ref = f"{prefix}#{heading.slug}" if prefix else f"#{heading.slug}"
        ok = write_clipboard_text(ref)
        if self._on_status_message:
            self._on_status_message(
                f"Copied {ref}" if ok else "Failed to copy link to clipboard"
            )

    # ------------------------------------------------------------------
    # Context Inspector Updates
    # ------------------------------------------------------------------
    def _add_context_card(self, title: str, spacing: int = 6) -> Gtk.Box:
        card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=spacing)
        card.get_style_context().add_class("context-metric-card")
        heading = Gtk.Label(label=title, xalign=0.0)
        heading.get_style_context().add_class("sidebar-section-title")
        card.pack_start(heading, False, False, 0)
        self._context_box.pack_start(card, False, False, 0)
        return card

    def _cancel_context_refresh(self, *_args) -> None:
        if self._context_refresh_id:
            GLib.source_remove(self._context_refresh_id)
            self._context_refresh_id = 0

    def _refresh_context(self) -> bool:
        self._context_refresh_id = 0
        self._show_context()
        return False

    def update_context(
        self, get_report: Callable[[], DocumentContextReport | None] | None, *, defer: bool = False
    ) -> None:
        self._cancel_context_refresh()
        self._get_report = get_report
        if not self._context_box.get_mapped():
            return
        if defer:
            # Rebuild the visible section list once after a burst of typing.
            self._context_refresh_id = GLib.timeout_add(150, self._refresh_context)
        else:
            self._show_context()

    def _show_context(self, _widget: Gtk.Widget | None = None) -> None:
        report = self._get_report() if self._get_report else None
        if report is not None and report is self._shown_report:
            return
        self._shown_report = report
        self._context_sibling_buttons = []
        self._agentic_context_card = None
        for child in list(self._context_box.get_children()):
            self._context_box.remove(child)

        if report is None:
            lbl = Gtk.Label(label="Open a document to inspect context metrics.")
            lbl.get_style_context().add_class("muted-label")
            lbl.set_margin_top(20)
            lbl.set_line_wrap(True)
            self._context_box.pack_start(lbl, False, False, 0)
            self._context_box.show_all()
            return

        metrics_card = self._add_context_card("Document metrics")
        grid = Gtk.Grid(column_spacing=12, row_spacing=4)
        rows_data = [
            ("Words", f"{report.words:,}"),
            ("Characters", f"{report.chars:,}"),
            ("Size", _format_bytes(report.bytes_size)),
            ("Lines", f"{report.lines:,}"),
            (
                "Reading time",
                f"~{report.reading_minutes} min" if report.reading_minutes else "< 1 min",
            ),
        ]
        for idx, (k, v) in enumerate(rows_data):
            kl = Gtk.Label(label=k)
            kl.get_style_context().add_class("muted-label")
            kl.set_xalign(0.0)
            vl = Gtk.Label(label=v)
            vl.set_xalign(1.0)
            vl.set_hexpand(True)
            grid.attach(kl, 0, idx, 1, 1)
            grid.attach(vl, 1, idx, 1, 1)
        metrics_card.pack_start(grid, False, False, 0)

        token_card = self._add_context_card("Estimated tokens")
        for label, value in (
            ("Total", report.est_tokens), ("Prose", report.prose_tokens), ("Code", report.code_tokens)
        ):
            row = Gtk.Box(spacing=8)
            key = Gtk.Label(label=label)
            key.get_style_context().add_class("muted-label")
            row.pack_start(key, False, False, 0)
            row.pack_end(Gtk.Label(label=f"{value:,}"), False, False, 0)
            token_card.pack_start(row, False, False, 0)

        art = report.agentic_artifact
        if art is not None or report.is_skill_doc:
            meta_card = self._add_context_card("Agentic artifact" if art is not None else "Agent metadata")
            self._agentic_context_card = meta_card

            if art is not None:
                environment = art.env_source.strip()
                scope = art.scope.strip()
                meta_grid = Gtk.Grid(column_spacing=8, row_spacing=4)
                meta_row = 0
                for name, value in (
                    ("Name", art.name.strip()),
                    ("Environment", environment),
                    ("Type", art.kind.strip()),
                    ("Scope", scope if scope.casefold() != environment.casefold() else ""),
                    ("Always apply", "Yes" if art.always_apply else ""),
                    ("Triggers", ", ".join(filter(None, (trigger.strip() for trigger in art.triggers)))),
                    ("Globs", ", ".join(filter(None, (glob.strip() for glob in art.globs)))),
                    ("Front-matter", ", ".join(report.front_matter_keys)),
                ):
                    if not value:
                        continue
                    key_label = Gtk.Label(label=name, xalign=0.0)
                    key_label.get_style_context().add_class("muted-label")
                    key_label.set_valign(Gtk.Align.START)
                    value_label = Gtk.Label(label=value, xalign=0.0, hexpand=True, wrap=True)
                    value_label.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
                    value_label.set_max_width_chars(18)
                    meta_grid.attach(key_label, 0, meta_row, 1, 1)
                    meta_grid.attach(value_label, 1, meta_row, 1, 1)
                    meta_row += 1
                if meta_row:
                    meta_card.pack_start(meta_grid, False, False, 0)

                normalized_links = [
                    (label.strip(), target.strip())
                    for label, target in art.sibling_links
                    if label.strip() and target.strip()
                ]
                if normalized_links:
                    links_hdr = Gtk.Label(label="Related files")
                    links_hdr.get_style_context().add_class("muted-label")
                    links_hdr.set_xalign(0.0)
                    meta_card.pack_start(links_hdr, False, False, 0)

                    for lbl_text, target in normalized_links:
                        link_btn = Gtk.Button(label=lbl_text)
                        link_btn.get_style_context().add_class("sidebar-action-btn")
                        link_btn.set_focus_on_click(False)
                        link_btn.set_tooltip_text(target)
                        link_btn.sibling_path = target  # type: ignore[attr-defined]
                        child_lbl = link_btn.get_child()
                        if isinstance(child_lbl, Gtk.Label):
                            child_lbl.set_xalign(0.0)
                            child_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                        link_btn.connect(
                            "clicked", self._handle_open_sibling_link, target
                        )
                        self._context_sibling_buttons.append(link_btn)
                        meta_card.pack_start(link_btn, False, False, 0)
            else:
                fm_info = (
                    "Front-matter keys: " + ", ".join(report.front_matter_keys)
                    if report.front_matter_keys
                    else "No YAML front-matter keys found."
                )
                skill_lbl = Gtk.Label(label=f"Agent instruction doc · {fm_info}")
                skill_lbl.get_style_context().add_class("muted-label")
                skill_lbl.set_xalign(0.0)
                skill_lbl.set_line_wrap(True)
                meta_card.pack_start(skill_lbl, False, False, 0)

        if report.warnings:
            warn_card = self._add_context_card(
                f"Checks and warnings ({len(report.warnings)})", spacing=4
            )
            for warning in report.warnings:
                wl = Gtk.Label(label=f"• {warning}")
                wl.set_xalign(0.0)
                wl.set_line_wrap(True)
                wl.set_max_width_chars(30)
                warn_card.pack_start(wl, False, False, 0)

        # Per-section breakdown
        if report.sections:
            sec_hdr = Gtk.Label(label="Tokens by section")
            sec_hdr.get_style_context().add_class("sidebar-section-title")
            sec_hdr.set_xalign(0.0)
            sec_hdr.set_margin_start(16)
            sec_hdr.set_margin_top(4)
            self._context_box.pack_start(sec_hdr, False, False, 0)

            sec_list = Gtk.ListBox()
            sec_list.set_selection_mode(Gtk.SelectionMode.NONE)
            sec_list.set_activate_on_single_click(True)
            sec_list.connect("row-activated", self._handle_section_activated)

            for sec in report.sections:
                row = Gtk.ListBoxRow()
                row.section_stats = sec  # type: ignore[attr-defined]

                sbox = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
                top = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)

                name_lbl = Gtk.Label(label=sec.title)
                name_lbl.set_xalign(0.0)
                name_lbl.set_ellipsize(Pango.EllipsizeMode.END)
                top.pack_start(name_lbl, True, True, 0)

                meta_lbl = Gtk.Label(label=f"~{sec.est_tokens:,} ({sec.pct_of_total:.0f}%)")
                meta_lbl.get_style_context().add_class("muted-label")
                top.pack_end(meta_lbl, False, False, 0)
                sbox.pack_start(top, False, False, 0)

                bar = Gtk.ProgressBar()
                bar.set_fraction(max(0.0, min(1.0, sec.pct_of_total / 100.0)))
                sbox.pack_start(bar, False, False, 0)

                row.add(sbox)
                sec_list.add(row)

            self._context_box.pack_start(sec_list, False, False, 0)

        self._context_box.show_all()

    def _handle_section_activated(
        self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None
    ) -> None:
        if row is None:
            return
        sec = getattr(row, "section_stats", None)
        if sec is not None and self._on_section_clicked:
            self._on_section_clicked(sec)

    def _handle_open_sibling_link(self, _btn: Gtk.Button, target_path: str) -> None:
        if not target_path or not self._on_open_agentic_file:
            return
        candidate = Path(target_path)
        if not candidate.is_absolute() and self._current_file:
            candidate = Path(self._current_file).parent / candidate
        self._on_open_agentic_file(str(candidate))

    # ------------------------------------------------------------------
    # Review Comments Updates
    # ------------------------------------------------------------------
    def update_comments(
        self,
        comments: list[ReviewComment],
        source_path: str | None = None,
        *,
        has_active_document: bool = True,
    ) -> None:
        self._current_file = source_path
        self._add_comment_btn.set_sensitive(has_active_document)

        count = len(comments)
        self._comments_count_label.set_text(
            f"{count} comment" if count == 1 else f"{count} comments"
        )
        self._comments_count_label.set_visible(count > 0)
        self._copy_review_btn.set_sensitive(count > 0)
        self._export_review_btn.set_sensitive(count > 0)

        if (
            self._comments_list.get_children()
            and comments == self._current_comments
        ):
            return
        # The review session edits its comment objects in place.
        self._current_comments = [replace(comment) for comment in comments]

        for child in list(self._comments_list.get_children()):
            self._comments_list.remove(child)

        if not comments:
            return

        for comment in comments:
            row = Gtk.ListBoxRow()
            row.comment_item = comment  # type: ignore[attr-defined]
            row.set_tooltip_text("Click to jump to this section")

            card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5)
            card.get_style_context().add_class("review-comment-card")

            hdr = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=4)
            heading_lbl = Gtk.Label(label=comment.heading)
            heading_lbl.get_style_context().add_class("sidebar-section-title")
            heading_lbl.set_xalign(0.0)
            heading_lbl.set_ellipsize(Pango.EllipsizeMode.END)
            hdr.pack_start(heading_lbl, True, True, 0)

            edit_btn = Gtk.Button(label="Edit")
            edit_btn.get_style_context().add_class("sidebar-action-btn")
            edit_btn.set_focus_on_click(False)
            edit_btn.connect("clicked", self._handle_edit_comment_clicked, comment)
            hdr.pack_end(edit_btn, False, False, 0)

            del_btn = Gtk.Button.new_from_icon_name("user-trash-symbolic", Gtk.IconSize.MENU)
            del_btn.set_tooltip_text("Delete comment")
            del_btn.get_accessible().set_name("Delete comment")
            del_btn.set_focus_on_click(False)
            del_btn.connect("clicked", self._handle_delete_comment_clicked, comment.id)
            hdr.pack_end(del_btn, False, False, 0)
            card.pack_start(hdr, False, False, 0)

            if comment.quote:
                snippet = comment.quote.replace("\n", " ")
                if len(snippet) > 140:
                    snippet = snippet[:137] + "…"
                quote_lbl = Gtk.Label(label=f'"{snippet}"')
                quote_lbl.get_style_context().add_class("muted-label")
                quote_lbl.set_xalign(0.0)
                quote_lbl.set_line_wrap(True)
                quote_lbl.set_max_width_chars(28)
                card.pack_start(quote_lbl, False, False, 0)

            fb_lbl = Gtk.Label(label=comment.feedback)
            fb_lbl.set_xalign(0.0)
            fb_lbl.set_line_wrap(True)
            fb_lbl.set_max_width_chars(28)
            card.pack_start(fb_lbl, False, False, 0)

            row.add(card)
            self._comments_list.add(row)

        self._comments_list.show_all()

    def _handle_add_comment(self, _btn: Gtk.Button) -> None:
        if self._on_add_comment:
            self._on_add_comment()

    def _handle_comment_row_activated(
        self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow | None
    ) -> None:
        if row is None:
            return
        comment = getattr(row, "comment_item", None)
        if comment is not None and self._on_comment_clicked:
            self._on_comment_clicked(comment)

    def _handle_edit_comment_clicked(
        self, _btn: Gtk.Button, comment: ReviewComment
    ) -> None:
        if self._on_edit_comment:
            self._on_edit_comment(comment)

    def _handle_delete_comment_clicked(self, _btn: Gtk.Button, comment_id: str) -> None:
        if self._on_delete_comment:
            self._on_delete_comment(comment_id)

    def _handle_copy_review(self, _btn: Gtk.Button) -> None:
        source_name = self._current_file or "Document"
        md = export_markdown(source_name, self._current_comments, include_metadata=False)
        ok = write_clipboard_text(md)
        if self._on_status_message:
            self._on_status_message(
                "Copied review comments as Markdown"
                if ok
                else "Failed to copy review comments to clipboard"
            )

    def _handle_export_review(self, _btn: Gtk.Button) -> None:
        self.export_review_dialog()

    def export_review_dialog(self, parent_window: Gtk.Window | None = None) -> str | None:
        """Open a Save dialog prefilled with <stem>.review.md and write exported Markdown."""
        toplevel = parent_window or self.get_toplevel()
        if not isinstance(toplevel, Gtk.Window):
            toplevel = None

        suggested = Path(default_review_path(self._current_file))
        dialog = Gtk.FileChooserNative.new(
            "Export Review Comments",
            toplevel,
            Gtk.FileChooserAction.SAVE,
            "_Save",
            "_Cancel",
        )
        dialog.set_do_overwrite_confirmation(True)
        if suggested.parent.is_dir():
            dialog.set_current_folder(str(suggested.parent))
        dialog.set_current_name(suggested.name)

        md_filter = Gtk.FileFilter()
        md_filter.set_name("Markdown files (*.md)")
        md_filter.add_pattern("*.md")
        dialog.add_filter(md_filter)

        saved_path: str | None = None
        if dialog.run() == Gtk.ResponseType.ACCEPT:
            filename = dialog.get_filename()
            if filename:
                content = export_markdown(
                    self._current_file or "Document", self._current_comments
                )
                try:
                    Path(filename).write_text(content, encoding="utf-8")
                    saved_path = filename
                    if self._on_comments_exported:
                        self._on_comments_exported(filename)
                    if self._on_status_message:
                        self._on_status_message(f"Exported review to {Path(filename).name}")
                except OSError as exc:
                    if self._on_status_message:
                        self._on_status_message(f"Export failed: {exc}")
        dialog.destroy()
        return saved_path
