"""Let the user inspect and select embedded Sublime buffers before import."""

from pathlib import Path

import gi

from mdviewer.controls import fit_dialog_width
from mdviewer.gtk_styles import install_note_header

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango  # noqa: E402


class SublimeImportDialog(Gtk.Dialog):
    BUFFER, SELECTED, AVAILABLE, TITLE, STATUS, SIZE, SNIPPET, TEXT, DETAIL, TOOLTIP = range(10)

    def __init__(self, parent, workspace, history, store):
        super().__init__(title="Import Sublime workspace", transient_for=parent,
                         destroy_with_parent=True, modal=True)
        self.store = store
        self.get_style_context().add_class("markveil-window")
        self.get_style_context().add_class("library-window")
        install_note_header(self)
        self.set_default_size(674, 446)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        accept = self.add_button("Import selected", Gtk.ResponseType.ACCEPT)
        accept.get_style_context().add_class("suggested-action")
        fit_dialog_width(self, max_width=674)
        self.set_response_sensitive(Gtk.ResponseType.ACCEPT, False)
        box = self.get_content_area()
        box.set_border_width(14)
        box.set_spacing(10)
        source = Gtk.Label(label=workspace.identity, selectable=True, xalign=0,
                           ellipsize=Pango.EllipsizeMode.MIDDLE, tooltip_text=workspace.identity)
        source.get_style_context().add_class("library-meta")
        box.pack_start(source, False, False, 0)

        self.model = Gtk.ListStore(object, bool, bool, str, str, str, str, str, str, str)
        for buffer in workspace.buffers:
            versions = history.get(buffer.identity, ())
            if buffer.body is None:
                status = "File reference"
            elif buffer.digest in versions:
                status = "Already imported"
            elif versions:
                status = "Changed version"
            else:
                status = "Unsaved file edits" if buffer.path else "Untitled buffer"
            snippet = " ".join(buffer.body[:200].split()) if buffer.body else ""
            title = buffer.path or buffer.title
            name = GLib.markup_escape_text(Path(buffer.path).name if buffer.path else buffer.title)
            preview = GLib.markup_escape_text(snippet or buffer.path or "")
            text = f"<b>{name}</b>"
            if preview:
                text += f"\n{preview}"
            size = f"{buffer.size:,} B"
            detail = f'<span font="9">{status}\n{size}</span>'
            tooltip = GLib.markup_escape_text("\n".join(filter(None, (title, status, size, snippet))))
            self.model.append([buffer, False, buffer.body is not None, title, status, size, snippet,
                               text, detail, tooltip])

        tree = Gtk.TreeView(model=self.model, search_column=self.TITLE, tooltip_column=self.TOOLTIP)
        tree.get_style_context().add_class("library-table")
        tree.get_accessible().set_name("Workspace buffers to import")
        tree.get_accessible().set_description("Press Space to select a buffer for import.")
        toggle = Gtk.CellRendererToggle()
        toggle.connect("toggled", lambda _cell, path: self.toggle(path))
        tree.append_column(Gtk.TreeViewColumn("Import", toggle, active=self.SELECTED,
                                              activatable=self.AVAILABLE, sensitive=self.AVAILABLE))
        text = Gtk.CellRendererText(xpad=8, ypad=8, ellipsize=Pango.EllipsizeMode.END)
        buffers = Gtk.TreeViewColumn("Buffer", text, markup=self.TEXT)
        buffers.set_expand(True)
        buffers.set_resizable(True)
        tree.append_column(buffers)
        meta = Gtk.CellRendererText(xpad=8, ypad=8)
        details = Gtk.TreeViewColumn("Status", meta, markup=self.DETAIL)
        details.set_resizable(True)
        tree.append_column(details)
        tree.connect("row-activated", lambda _tree, path, _col: self.toggle(path))
        tree.connect("key-press-event", self._key_press)
        scroll = Gtk.ScrolledWindow(hscrollbar_policy=Gtk.PolicyType.NEVER)
        scroll.get_style_context().add_class("library-table-frame")
        scroll.add(tree)
        box.pack_start(scroll, True, True, 0)

        if any(buffer.body is None for buffer in workspace.buffers):
            row = Gtk.Box(spacing=8)
            help_text = Gtk.Label(label="Search file references with Find Notes.",
                                  wrap=True, xalign=0, max_width_chars=36)
            help_text.get_style_context().add_class("library-meta")
            row.pack_start(help_text, True, True, 0)
            folder = Gtk.Button(label="Add folder…", relief=Gtk.ReliefStyle.NONE,
                                valign=Gtk.Align.CENTER)
            folder.set_tooltip_text("Add folder to Find Notes")
            folder.get_accessible().set_name("Add folder to Find Notes")
            folder.connect("clicked", self._choose_folder, str(Path(workspace.identity).parent))
            row.add(folder)
            box.add(row)

        self.status = Gtk.Label(xalign=0, wrap=True, wrap_mode=Pango.WrapMode.WORD_CHAR)
        self.status.get_style_context().add_class("library-meta")
        self.status.get_style_context().add_class("library-footer")
        self.status.get_accessible().set_name("Import status")
        self.status.set_text("Space selects a buffer to keep in the Inbox." if workspace.buffers
                             else "This workspace has no open buffers.")
        box.add(self.status)
        self.show_all()
        if len(self.model):
            tree.set_cursor(0)
            tree.grab_focus()

    def selected_buffers(self):
        return [row[self.BUFFER] for row in self.model if row[self.SELECTED]]

    def toggle(self, path):
        row = self.model[path]
        if row[self.AVAILABLE]:
            row[self.SELECTED] = not row[self.SELECTED]
            self.set_response_sensitive(Gtk.ResponseType.ACCEPT, bool(self.selected_buffers()))

    def _key_press(self, tree, event):
        if event.keyval != Gdk.KEY_space:
            return False
        path, _column = tree.get_cursor()
        if path is not None:
            self.toggle(path)
        return True

    def _choose_folder(self, _button, parent_folder):
        chooser = Gtk.FileChooserNative.new("Add folder to Find Notes", self,
                                             Gtk.FileChooserAction.SELECT_FOLDER, "Add folder", "Cancel")
        try:
            chooser.set_current_folder(parent_folder)
            if chooser.run() == Gtk.ResponseType.ACCEPT:
                path = chooser.get_filename()
                self.store.add_root(path)
                self.status.set_text(f"Find Notes now searches {path}.")
        except (ValueError, OSError) as exc:
            self.status.set_text(f"Could not add the folder: {exc}")
        finally:
            chooser.destroy()
