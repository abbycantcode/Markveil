"""Explicit local PNG insertion. The history services stay text-only."""

from __future__ import annotations

import os
from pathlib import Path
from tempfile import mkstemp

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import GdkPixbuf, Gtk, Pango  # noqa: E402


class ImagePasteDialog(Gtk.Dialog):
    def __init__(self, parent, image, document: Path) -> None:
        super().__init__(title="Paste image", transient_for=parent, modal=True,
                         destroy_with_parent=True, use_header_bar=True)
        self.get_style_context().add_class("markveil-window")
        self.get_titlebar().get_style_context().add_class("main-headerbar")
        self.get_titlebar().set_has_subtitle(False)
        self.add_button("Cancel", Gtk.ResponseType.CANCEL).set_relief(Gtk.ReliefStyle.NONE)
        insert = self.add_button("Insert", Gtk.ResponseType.ACCEPT)
        insert.get_style_context().add_class("suggested-action")
        self.set_default_response(Gtk.ResponseType.ACCEPT)
        area = self.get_content_area()
        area.set_border_width(16)
        area.set_spacing(10)
        w, h = image.get_width(), image.get_height()
        scale = min(380 / w, 210 / h, 1)
        preview = image.scale_simple(max(1, round(w * scale)), max(1, round(h * scale)),
                                     GdkPixbuf.InterpType.BILINEAR)
        area.add(Gtk.Image.new_from_pixbuf(preview))
        self.alt = Gtk.Entry(placeholder_text="Describe the image", activates_default=True)
        self.alt.get_accessible().set_name("Alternative text")
        area.add(Gtk.Label(label="Alternative text", xalign=0))
        area.add(self.alt)
        info = Gtk.Label(label=f"{w} × {h} · Saves a PNG beside {document.name}. "
                               "Undo removes the link and keeps the file.",
                         xalign=0, wrap=True, max_width_chars=45)
        info.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        info.get_style_context().add_class("muted-label")
        area.add(info)
        self.show_all()
        self.alt.grab_focus()


def save_image(document: Path, image, alt: str) -> str:
    """Write a unique private file, removing partial output if the write fails."""
    if not document.is_file():
        raise OSError("Save the Markdown document before inserting an image.")
    ok, data = image.save_to_bufferv("png", [], [])
    if not ok or not data:
        raise OSError("Could not encode the clipboard image.")
    handle, name = mkstemp(dir=document.parent, prefix="screenshot-", suffix=".png")
    path = Path(name)
    try:
        with os.fdopen(handle, "wb") as output:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
    except OSError:
        path.unlink(missing_ok=True)
        raise
    # Backslash-escaped brackets would be read as display math by the renderer.
    literal = " ".join(alt.splitlines()).strip()
    label = "".join(f"&#{ord(c)};" if c in r"\[]&<>$`" else c for c in literal)
    return f"![{label}]({path.name})"
