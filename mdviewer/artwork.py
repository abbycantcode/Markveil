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
