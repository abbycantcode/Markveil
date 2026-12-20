"""Markveil's folding-paper artwork. Only the dashboard loads the panorama."""

from __future__ import annotations

from functools import lru_cache
from math import pi
from pathlib import Path
from string import Template

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GdkPixbuf, Gtk  # noqa: E402

from mdviewer.gtk_styles import _hex_to_rgb_floats  # noqa: E402
from mdviewer.themes import THEMES, _mix  # noqa: E402


@lru_cache(maxsize=2)
def _landscape(theme_id: str):
    theme = THEMES[theme_id]
    accent = theme.accent
    dark = theme.is_dark
    ground = _mix(theme.bg, accent, .075 if dark else .058)
    if dark:
        colors = dict(
            sky=_mix(theme.surface, accent, .16), mist=_mix(theme.bg, accent, .55),
            sun=theme.warning_fg, glow=theme.heading, far=_mix(theme.bg, accent, .32),
            ridge=_mix(theme.surface, accent, .38), near=_mix(theme.surface, accent, .15),
            deep=_mix(theme.surface, "#050609", .35), page=_mix(theme.surface, accent, .55),
            paper=_mix(theme.heading, accent, .84),
        )
    else:
        colors = dict(
            sky="#D5EAE5", mist="#FFF3D8", sun="#F1AE65", glow="#FFDFAB",
            far="#C4D8C5", ridge="#84B6A5", near="#3D8B80", deep="#084E50",
            page="#D5E6CC", paper="#FFFCED",
        )
    path = Path(__file__).resolve().parents[1] / "assets" / "artwork" / "horizon.svg"
    art = Template(path.read_text(encoding="utf-8")).substitute(ground=ground, **colors)
    loader = GdkPixbuf.PixbufLoader.new_with_type("svg")
    loader.set_size(1320, 400)
    loader.write(art.encode())
    loader.close()
    return loader.get_pixbuf(), ground


class Horizon(Gtk.Box):
    """Let the illustration yield to the launch buttons as the window narrows."""

    def __init__(self, theme_id: str):
        super().__init__(orientation=Gtk.Orientation.VERTICAL)
        self.theme_id = theme_id

    def do_draw(self, cr):
        image, ground = _landscape(self.theme_id)
        width, height = self.get_allocated_width(), self.get_allocated_height()
        cr.save()
        radius = 16
        for i, (x, y) in enumerate(((width-radius, radius), (width-radius, height-radius),
                                     (radius, height-radius), (radius, radius))):
            cr.arc(x, y, radius, (i-1)*pi/2, i*pi/2)
        cr.close_path()
        cr.clip()
        cr.set_source_rgb(*_hex_to_rgb_floats(ground))
        cr.paint()
        # At the most compact size the two actions wrap underneath the title.
        # Keep the sun round and the title on a quiet area, including when
        # the UI text is large. Clip the far right rather than stretch the art.
        art_width = height * 3.3
        origin = max(width - art_width, width * .67 - art_width * .56)
        cr.translate(origin, 0)
        cr.scale(art_width / image.get_width(), height / image.get_height())
        Gdk.cairo_set_source_pixbuf(cr, image, 0, 0)
        cr.paint_with_alpha(min(1, width / 500))
        cr.restore()
        return Gtk.Box.do_draw(self, cr)


class DocumentGlyph(Gtk.DrawingArea):
    """One folded sheet for the library, tab row and switcher. No file reads."""

    def __init__(self, path=None, *, large=False):
        super().__init__(width_request=34 if large else 18, height_request=40 if large else 18,
                         valign=Gtk.Align.CENTER)
        self.large = large
        self.kind = ""
        self.get_style_context().add_class("document-glyph")
        self.set_document(path)

    def set_document(self, path, *, note=False, clipboard=False, diff=False):
        from mdviewer.markdown_engine import detect_file_kind

        kind = detect_file_kind(path)
        if diff:
            kind = "diff"
        elif note:
            kind = "note"
        elif clipboard and not path:
            kind = "clipboard"
        elif path and Path(path).suffix.lower() in (".csv", ".tsv"):
            kind = "table"
        elif kind in ("yaml", "toml", "json", "jsonc"):
            kind = "data"
        if self.kind == kind:
            return
        style = self.get_style_context()
        if self.kind:
            style.remove_class("file-" + self.kind)
        self.kind = kind
        style.add_class("file-" + kind)
        self.queue_draw()

    def do_draw(self, cr):
        ink = self.get_style_context().get_color(self.get_state_flags())

        def color(alpha):
            cr.set_source_rgba(ink.red, ink.green, ink.blue, alpha)

        def path(*points):
            cr.move_to(*points[0])
            for point in points[1:]:
                cr.line_to(*point)

        cr.save()
        if self.large:
            cr.translate(-2, 1)
            cr.scale(1.9, 1.9)
        else:
            cr.scale(.9, .9)
        cr.set_line_join(1)
        cr.set_line_cap(1)
        # A quiet edge and a tinted corner give the small glyph a recognisable silhouette.
        cr.move_to(3, 16.5)
        cr.line_to(3, 3.5)
        cr.curve_to(3, 2, 4, 1.5, 5, 1.5)
        cr.line_to(11.5, 1.5)
        cr.line_to(17, 7)
        cr.line_to(17, 16.5)
        cr.curve_to(17, 18, 16, 18.5, 15, 18.5)
        cr.line_to(5, 18.5)
        cr.curve_to(4, 18.5, 3, 18, 3, 16.5)
        color(.10 if self.large else .04)
        cr.fill_preserve()
        color(.56 if self.large else .88)
        cr.set_line_width(.72 if self.large else 1.42)
        cr.stroke()
        path((11.5, 1.6), (11.5, 5.6), (12.9, 7), (16.8, 7))
        color(.43)
        cr.fill()
        color(1)
        cr.set_line_width(1.25 if self.large else 1.55)
        if self.kind == "markdown":
            path((6.1, 14.6), (6.1, 9.4), (8.3, 12.1), (10.5, 9.4), (10.5, 14.6))
            path((13.55, 9.4), (13.55, 14.4))
            path((12.3, 13.1), (13.55, 14.6), (14.8, 13.1))
        elif self.kind in ("code", "data"):
            path((7.8, 9.6), (5.6, 12), (7.8, 14.4))
            path((12.2, 9.6), (14.4, 12), (12.2, 14.4))
            if self.kind == "code":
                path((10.6, 9.5), (9.4, 14.5))
        elif self.kind == "diff":
            path((6, 12), (9.7, 12))
            path((7.85, 10.15), (7.85, 13.85))
            path((11.7, 12), (14.2, 12))
        elif self.kind == "table":
            cr.rectangle(6.3, 9.3, 7.4, 5.5)
            path((6.3, 12), (13.7, 12))
            path((9.5, 9.5), (9.5, 14.8))
        elif self.kind == "mermaid":
            path((10, 9), (10, 11), (6.5, 11), (6.5, 14.3))
            path((10, 11), (13.5, 11), (13.5, 14.3))
        else:
            path((6.5, 9.7), (13.5, 9.7))
            path((6.5, 13.4), (11.1, 13.4))
        cr.stroke()
        cr.restore()
        return False
