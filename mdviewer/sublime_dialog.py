"""Let the user inspect and select embedded Sublime buffers before import."""

from pathlib import Path

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, Gtk, Pango  # noqa: E402


class SublimeImportDialog(Gtk.Dialog):
    BUFFER, SELECTED, AVAILABLE, TITLE, STATUS, SIZE, SNIPPET = range(7)

    def __init__(self, parent, workspace, history, store):
        super().__init__(title="Import Sublime workspace", transient_for=parent,
                         destroy_with_parent=True, modal=True)
        self.store = store
        self.get_style_context().add_class("markveil-window")
        self.set_default_size(800, 410)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL)
        accept = self.add_button("Import selected", Gtk.ResponseType.ACCEPT)
        accept.get_style_context().add_class("suggested-action")
        self.set_response_sensitive(Gtk.ResponseType.ACCEPT, False)
        box = self.get_content_area()
        box.set_border_width(12)
        box.set_spacing(8)
        box.add(Gtk.Label(label=workspace.identity, selectable=True, xalign=0, wrap=True))

        self.model = Gtk.ListStore(object, bool, bool, str, str, str, str)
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
            self.model.append([buffer, False, buffer.body is not None, buffer.path or buffer.title, status,
                               f"{buffer.size:,} B", snippet])

        tree = Gtk.TreeView(model=self.model)
        tree.get_accessible().set_name("Workspace buffers to import")
        tree.set_search_column(self.TITLE)
        tree.set_tooltip_column(self.TITLE)
        toggle = Gtk.CellRendererToggle()
        toggle.connect("toggled", lambda _cell, path: self.toggle(path))
        tree.append_column(Gtk.TreeViewColumn("Import", toggle, active=self.SELECTED,
                                              activatable=self.AVAILABLE, sensitive=self.AVAILABLE))
        for title, index in (("Buffer", self.TITLE), ("Status", self.STATUS),
                             ("Size", self.SIZE), ("Preview", self.SNIPPET)):
            cell = Gtk.CellRendererText(xpad=9, ypad=6)
            column = Gtk.TreeViewColumn(title, cell, text=index)
            if index in (self.TITLE, self.SNIPPET):
                cell.set_property("ellipsize", Pango.EllipsizeMode.END)
                column.set_expand(True)
                column.set_min_width(85)
            tree.append_column(column)
        tree.connect("row-activated", lambda _tree, path, _col: self.toggle(path))
        tree.connect("key-press-event", self._key_press)
        scroll = Gtk.ScrolledWindow()
        scroll.get_style_context().add_class("results-frame")
        scroll.add(tree)
        box.pack_start(scroll, True, True, 0)

        if any(buffer.body is None for buffer in workspace.buffers):
            row = Gtk.Box(spacing=8)
            row.add(Gtk.Label(label="File references can be searched in their original folder.",
                              wrap=True, xalign=0))
            folder = Gtk.Button(label="Add folder to Find Notes…")
            folder.connect("clicked", self._choose_folder, str(Path(workspace.identity).parent))
            row.add(folder)
            box.add(row)

        self.status = Gtk.Label(xalign=0, wrap=True)
        self.status.get_accessible().set_name("Import status")
        self.status.set_text("Select the buffers to keep in the Inbox." if workspace.buffers
                             else "This workspace has no open buffers.")
        box.add(self.status)
        self.show_all()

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
