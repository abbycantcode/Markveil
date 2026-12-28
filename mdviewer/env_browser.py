"""Browse agent files by environment in the sidebar and on the welcome screen."""

from __future__ import annotations

from collections import Counter
from pathlib import Path
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")

from gi.repository import GLib, Gtk, Pango  # noqa: E402

from mdviewer.controls import icon_button, search_field  # noqa: E402
from mdviewer.agent_sessions import NAMES, locations  # noqa: E402
from mdviewer.session_browser import SessionBrowser  # noqa: E402
from mdviewer.agentic_env import (  # noqa: E402
    AgenticArtifact,
    AgenticCatalog,
    discover_agentic_catalog_async,
    find_project_root,
)

_ENV_NAMES = {
    "agents": "Shared agents",
    **NAMES,
    "project": "Project files",
}
_KIND_NAMES = {
    "skill": "Skill",
    "agent": "Agent",
    "rule": "Rule",
    "command": "Command",
    "reference": "Reference",
    "prompt": "Prompt",
    "memory": "Memory",
    "config": "Config",
}
_PAGE_SIZE = 35


def _environment_name(source: str) -> str:
    return _ENV_NAMES.get(source, source.replace("-", " ").title())


def _artifact_title(artifact: AgenticArtifact) -> str:
    path = Path(artifact.rel_path)
    owner = path.parent.parent
    if (
        path.suffix in (".yaml", ".yml")
        and path.parent.name == "agents"
        and owner.parent.name in ("skills", "skills-cursor")
        and artifact.name == path.stem
    ):
        return owner.name
    return artifact.name or path.name


def _label(text: str = "", style: str = "", *, ellipsize=Pango.EllipsizeMode.END) -> Gtk.Label:
    label = Gtk.Label(label=text, xalign=0)
    label.set_ellipsize(ellipsize)
    if style:
        label.get_style_context().add_class(style)
    return label


class AgenticEnvBrowser(Gtk.Box):
    """List agent environments and let the user browse the files in each."""

    def __init__(
        self,
        on_open_file: Callable[[str], None] | None,
        *,
        project_root: str | Path | None = None,
        compact: bool = False,
    ) -> None:
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.get_style_context().add_class("env-browser")
        self._compact = compact
        self._history = False
        self.sessions = None
        self._browser = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=7)
        self.pack_start(self._browser, True, True, 0)
        self._on_open_file = on_open_file
        self._project_root = Path(project_root) if project_root is not None else None
        self._catalog: AgenticCatalog | None = None
        self._scan_seq = 0
        self._loading = False
        self._destroyed = False
        self._scan_error = False
        self._environment: str | None = None
        self._files: list[AgenticArtifact] = []
        self._shown_files = 0
        self._file_names: Counter[str] = Counter()

        self._search = Gtk.SearchEntry(placeholder_text="Search files", width_chars=10)
        self._search.get_accessible().set_name("Search agent files")

        heading = Gtk.Box(spacing=6)
        self._back = Gtk.Button.new_from_icon_name("go-previous-symbolic", Gtk.IconSize.MENU)
        self._back.set_tooltip_text("All agent environments")
        self._back.get_accessible().set_name("All agent environments")
        self._back.set_no_show_all(True)
        self._back.connect("clicked", self._go_back)
        heading.pack_start(self._back, False, False, 0)
        self._title = _label("Agent environments", "sidebar-section-title")
        self._title.set_no_show_all(not compact)
        heading.pack_start(self._title, compact, compact, 0)
        if not compact:
            heading.pack_start(search_field(self._search), True, True, 0)
        self._count = _label(style="env-count")
        heading.pack_start(self._count, False, False, 0)
        self._recent = icon_button("markveil-history-symbolic", "Browse sessions by agent")
        self._recent.set_no_show_all(True)
        self._recent.connect("clicked", self._show_providers)
        heading.pack_start(self._recent, False, False, 0)
        self._refresh = Gtk.Button.new_from_icon_name("view-refresh-symbolic", Gtk.IconSize.MENU)
        self._refresh.set_tooltip_text("Refresh agent environments")
        self._refresh.get_accessible().set_name("Refresh agent environments")
        self._refresh.connect("clicked", lambda _button: self.refresh(force=True))
        heading.pack_start(self._refresh, False, False, 0)
        self._browser.pack_start(heading, False, False, 0)

        self._scope = Gtk.ComboBoxText()
        for value, label in (("all", "All scopes"), ("project", "Project"), ("global", "Global")):
            self._scope.append(value, label)

        self._kind = Gtk.ComboBoxText()
        self._kind.append("all", "All types")
        for value, label in _KIND_NAMES.items():
            self._kind.append(value, label)

        filters = self._filters = Gtk.Box(spacing=6, homogeneous=compact)
        for combo, label in ((self._scope, "Filter by scope"), (self._kind, "Filter by file type")):
            combo.set_active_id("all")
            combo.set_tooltip_text(label)
            combo.get_accessible().set_name(label)
            combo.connect("changed", self._render)
            filters.pack_start(combo, compact, compact, 0)

        if compact:
            self._browser.pack_start(search_field(self._search), False, False, 0)
        self._browser.pack_start(filters, False, False, 0)
        self._search.connect("search-changed", self._render)

        self._scrolled = Gtk.ScrolledWindow()
        self._scrolled.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        if not compact:
            self._scrolled.set_propagate_natural_height(True)
        self._list = Gtk.ListBox(selection_mode=Gtk.SelectionMode.NONE)
        self._list.get_style_context().add_class("env-results")
        self._list.connect("row-activated", self._activate_row)
        self._empty = Gtk.Label(xalign=0, wrap=True)
        self._empty.get_style_context().add_class("env-empty")
        self._list.set_placeholder(self._empty)
        self._empty.show()
        self._scrolled.add(self._list)
        self._browser.pack_start(self._scrolled, True, True, 0)

        self.connect("map", lambda _widget: GLib.idle_add(self._ensure_catalog))
        self.connect("destroy", self._on_destroy)

    def _on_destroy(self, _widget: Gtk.Widget) -> None:
        self._destroyed = True

    def _ensure_catalog(self) -> bool:
        if not self._destroyed and self.get_mapped() and self._catalog is None and not self._loading:
            self.refresh()
        return False

    def set_project_context(self, file_path: str | None) -> None:
        root = find_project_root(file_path)
        if root == self._project_root:
            return
        self._project_root = root
        self._scan_seq += 1
        self._catalog = None
        self._loading = False
        if self.get_mapped():
            self.refresh()

    def refresh(self, *, force: bool = False) -> None:
        self._scan_seq += 1
        scan_seq = self._scan_seq
        self._loading = True
        self._scan_error = False
        self._render()

        def apply_catalog(catalog: AgenticCatalog) -> bool:
            if not self._destroyed and scan_seq == self._scan_seq:
                self.set_catalog(catalog)
            return False

        try:
            discover_agentic_catalog_async(
                lambda catalog: GLib.idle_add(apply_catalog, catalog),
                project_root=self._project_root,
                force_refresh=force,
            )
        except RuntimeError:
            self._loading = False
            self._scan_error = True
            self._render()

    def set_catalog(self, catalog: AgenticCatalog) -> None:
        """Show this catalog and discard results from any earlier scan."""
        self._scan_seq += 1
        self._catalog = catalog
        self._loading = False
        self._scan_error = False
        self._render()

    def _render(self, *_args: object) -> None:
        for row in self._list.get_children():
            row.destroy()
        self._refresh.set_sensitive(not self._loading)
        self._filters.set_visible(not self._history)
        self._refresh.set_visible(not self._history)
        self._recent.set_visible(not self._history and self._environment is None)
        self._back.set_visible(self._history or self._environment is not None)
        self._title.set_visible(self._history or self._compact or self._environment is not None)
        if self._scrolled.get_propagate_natural_height():
            self._scrolled.set_max_content_height(260 if self._environment or self._history else 350)
        title = "Environments" if self._compact else "Agent environments"
        if self._environment:
            title = _environment_name(self._environment)
        if self._history:
            title = "Sessions"
        self._title.set_text(title)
        self._title.set_tooltip_text(title)

        scope = self._scope.get_active_id() or "all"
        kind = self._kind.get_active_id() or "all"
        query = self._search.get_text().strip()
        self._scrolled.get_vadjustment().set_value(0)
        if self._history:
            self._count.set_text("")
            self._empty.set_text("No matching agents.")
            for source in sorted(NAMES, key=_environment_name):
                if query.casefold() in NAMES[source].casefold():
                    self._append_sessions(source, NAMES[source] if source != "chatgpt" else "ChatGPT · Open export…")
            return
        # Environment labels can differ from their directory names.
        if self._catalog:
            env_source = self._environment or "all"
            matching_sources = {
                source for source in self._catalog.counts_by_env()
                if query and query.casefold() in _environment_name(source).casefold()
            }
            if matching_sources:
                filtered = [
                    art for art in self._catalog.filter(scope, env_source, kind)
                    if art.env_source in matching_sources
                ]
                matching_paths = {art.path for art in filtered}
                filtered.extend(
                    art for art in self._catalog.filter(scope, env_source, kind, query)
                    if art.path not in matching_paths
                )
            else:
                filtered = self._catalog.filter(scope, env_source, kind, query)
        else:
            filtered = []

        count = len(filtered)
        self._count.set_text(f"{count:,} {'file' if count == 1 else 'files'}" if count else "")
        if self._loading:
            self._empty.set_text("Scanning agent environments…")
        elif self._scan_error:
            self._empty.set_text("Couldn’t scan agent environments. Try refreshing.")
        elif query or scope != "all" or kind != "all":
            self._empty.set_text("No files match these filters.")
        elif self._environment:
            self._empty.set_text("No files in this environment.")
        else:
            self._empty.set_text("No agent files found.")

        if self._environment:
            if self._environment in NAMES and query.casefold() in title.casefold():
                self._append_sessions(self._environment, "Recent sessions")
            self._files = filtered
            self._shown_files = 0
            self._file_names = Counter(_artifact_title(art).casefold() for art in filtered)
            self._append_files()
        else:
            groups: dict[str, Counter[str]] = {}
            for art in filtered:
                groups.setdefault(art.env_source, Counter())[art.scope] += 1
            if self._catalog and scope == kind == "all":
                for source, path in locations().items():
                    if source not in groups and query.casefold() in NAMES[source].casefold() and path.exists():
                        groups[source] = Counter()
            for source in sorted(groups, key=_environment_name):
                if groups[source]:
                    self._append_environment(source, groups[source], scope)
                else:
                    self._append_sessions(source, NAMES[source], subtitle="Sessions")

    def _append_sessions(self, source, label, subtitle=""):
        line = Gtk.Box(spacing=8)
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.add(_label(label, "env-name"))
        if subtitle:
            text.add(_label(subtitle, "env-meta"))
        line.pack_start(text, True, True, 0)
        line.add(Gtk.Image.new_from_icon_name("go-next-symbolic", Gtk.IconSize.MENU))
        row = self._add_row(line, "env-group", f"{NAMES[source]} sessions")
        row.sessions = source

    def _show_providers(self, _button):
        self._history = True
        self._file_query = self._search.get_text()
        self._search.set_text("")
        self._search.set_placeholder_text("Search agents")
        self._search.get_accessible().set_name("Search agents")
        self._render()
        self._back.grab_focus()

    def _show_sessions(self, source):
        export = None
        if source == "chatgpt":
            chooser = Gtk.FileChooserNative.new("Open ChatGPT conversations JSON", self.get_toplevel(),
                                                Gtk.FileChooserAction.OPEN, "Open", "Cancel")
            if chooser.run() == Gtk.ResponseType.ACCEPT and chooser.get_filename():
                export = Path(chooser.get_filename())
            chooser.destroy()
            if export is None:
                return
        self._browser.set_no_show_all(True)
        self._browser.hide()
        self.sessions = SessionBrowser(source, self._compact, self._close_sessions, export)
        self.pack_start(self.sessions, True, True, 0)
        self.sessions.show_all()
        self.sessions.back.grab_focus()

    def _close_sessions(self):
        source = self.sessions.source
        self.sessions.destroy()
        self.sessions = None
        self._browser.set_no_show_all(False)
        self._browser.show()
        for row in self._list.get_children():
            if getattr(row, "sessions", None) == source:
                row.grab_focus()
                break

    def _append_environment(self, source: str, counts: Counter[str], scope: str) -> None:
        name = _environment_name(source)
        total = sum(counts.values())
        if len(counts) == 1:
            subtitle = next(iter(counts)).title()
        else:
            subtitle = " · ".join(f"{counts[key]:,} {key}" for key in ("project", "global") if counts[key])
        text = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        text.pack_start(_label(name, "env-name"), False, False, 0)
        if source in NAMES:
            subtitle = " · ".join(filter(None, (subtitle if scope == "all" else "", "Sessions")))
        if (scope == "all" or source in NAMES) and subtitle:
            text.pack_start(_label(subtitle, "env-meta"), False, False, 0)

        content = Gtk.Box(spacing=8)
        content.pack_start(text, True, True, 0)
        content.pack_start(_label(f"{total:,}", "env-count"), False, False, 0)
        content.pack_start(
            Gtk.Image.new_from_icon_name("go-next-symbolic", Gtk.IconSize.MENU), False, False, 0
        )
        self._add_row(content, "env-group", f"{name}, {total:,} files", environment=source)

    def _append_files(self) -> None:
        for art in self._files[self._shown_files : self._shown_files + _PAGE_SIZE]:
            name = _artifact_title(art)
            repeated = self._file_names[name.casefold()] > 1

            kind = _KIND_NAMES.get(art.kind, art.kind.title())
            detail = f"{kind} · {art.scope.title()}"
            content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
            content.pack_start(_label(name), False, False, 0)
            content.pack_start(_label(detail, "env-meta"), False, False, 0)
            if repeated:
                content.pack_start(
                    _label(art.rel_path, "env-meta", ellipsize=Pango.EllipsizeMode.START),
                    False, False, 0,
                )
            hint = "\n".join(part for part in (art.path, art.description) if part)
            accessible_name = f"{name}, {detail}, {art.rel_path}" if repeated else f"{name}, {detail}"
            self._add_row(content, "env-file", accessible_name, path=art.path).set_tooltip_text(hint)

        self._shown_files = min(self._shown_files + _PAGE_SIZE, len(self._files))
        remaining = len(self._files) - self._shown_files
        if remaining:
            label = f"Show {min(_PAGE_SIZE, remaining)} more"
            self._add_row(_label(label), "env-more", label)

    def _add_row(
        self,
        child: Gtk.Widget,
        style: str,
        accessible_name: str,
        *,
        environment: str | None = None,
        path: str | None = None,
    ) -> Gtk.ListBoxRow:
        row = Gtk.ListBoxRow()
        row.environment = environment
        row.file_path = path
        row.get_style_context().add_class(style)
        row.get_accessible().set_name(accessible_name)
        row.add(child)
        self._list.add(row)
        row.show_all()
        return row

    def _activate_row(self, _listbox: Gtk.ListBox, row: Gtk.ListBoxRow) -> None:
        if hasattr(row, "sessions"):
            self._show_sessions(row.sessions)
        elif row.environment is not None:
            self._environment = row.environment
            self._render()
            self._back.grab_focus()
        elif row.file_path:
            if self._on_open_file:
                self._on_open_file(row.file_path)
        else:
            index = row.get_index()
            row.destroy()
            self._append_files()
            next_row = self._list.get_row_at_index(index)
            if next_row is not None:
                next_row.grab_focus()

    def _go_back(self, _button: Gtk.Button) -> None:
        if self._history:
            self._history = False
            self._search.set_text(self._file_query)
            self._search.set_placeholder_text("Search files")
            self._search.get_accessible().set_name("Search agent files")
            self._render()
            self._recent.grab_focus()
            return
        environment = self._environment
        self._environment = None
        self._render()
        for row in self._list.get_children():
            if row.environment == environment:
                row.grab_focus()
                break
        else:
            self._search.grab_focus()
