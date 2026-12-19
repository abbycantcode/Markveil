"""The same visual theme chooser in the workspace and Preferences."""

from __future__ import annotations

from math import pi
from typing import Callable

import gi

gi.require_version("Gtk", "3.0")
from gi.repository import Gtk  # noqa: E402

from mdviewer.controls import attach_menu  # noqa: E402
from mdviewer.gtk_styles import _hex_to_rgb_floats  # noqa: E402
from mdviewer.themes import THEMES, ThemeSpec, theme_preference  # noqa: E402


class ThemeSample(Gtk.DrawingArea):
    """A tiny document drawn with the actual editor inks, including its current line."""

    def __init__(self, theme: ThemeSpec):
        super().__init__(width_request=46, height_request=30, valign=Gtk.Align.CENTER)
        self.theme = theme
        self.connect("draw", self._paint)

    def _paint(self, _widget, cr):
        theme = self.theme
        for index, (x, y) in enumerate(((40, 6), (40, 24), (6, 24), (6, 6))):
            cr.arc(x, y, 5, (index - 1) * pi / 2, index * pi / 2)
        cr.close_path()
        cr.set_source_rgb(*_hex_to_rgb_floats(theme.bg))
        cr.fill_preserve()
        cr.set_source_rgb(*_hex_to_rgb_floats(theme.border_strong))
        cr.set_line_width(1)
        cr.stroke()
        cr.set_source_rgb(*_hex_to_rgb_floats(theme.current_line))
        cr.rectangle(1, 15, 44, 6)
        cr.fill()
        for x, y, w, color in (
            (7, 7, 18, theme.accent), (7, 12, 32, theme.text),
            (7, 17, 12, theme.syntax_keyword), (21, 17, 13, theme.syntax_string),
            (7, 22, 16, theme.muted),
        ):
            cr.set_source_rgb(*_hex_to_rgb_floats(color))
            cr.rectangle(x, y, w, 2)
            cr.fill()
        return False


class ThemeMenu(Gtk.MenuButton):
    """Preview before committing. A separate system setting tracks light/dark desktops."""

    def __init__(self, selected: str, choose: Callable[[str], None] | None = None):
        super().__init__(valign=Gtk.Align.CENTER)
        self.set_focus_on_click(False)
        self._choose = choose
        self._selected = ""
        self._label = None
        if choose:
            self.set_image(Gtk.Image.new_from_icon_name("markveil-theme-symbolic", Gtk.IconSize.LARGE_TOOLBAR))
        else:
            content = Gtk.Box(spacing=8)
            self._swatch = ThemeSample(THEMES["folio"])
            self._swatch.set_no_show_all(True)
            content.add(self._swatch)
            self._label = Gtk.Label(xalign=0, width_chars=12)
            content.pack_start(self._label, True, True, 0)
            content.add(Gtk.Image.new_from_icon_name("pan-down-symbolic", Gtk.IconSize.MENU))
            self.add(content)
            self.get_style_context().add_class("theme-field")

        self._options = {}
        popup = Gtk.Popover.new(self)
        popup.get_style_context().add_class("markveil-popover")
        scroll = Gtk.ScrolledWindow()
        scroll.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        scroll.set_propagate_natural_height(True)
        scroll.set_max_content_height(410)
        options = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2, margin=4, width_request=222)
        for key, theme in THEMES.items():
            self._option(options, key, theme.name, ThemeSample(theme))
        options.add(Gtk.Separator(margin_top=4, margin_bottom=4))
        self._option(options, "auto", "Follow system",
                     Gtk.Image.new_from_icon_name("video-display-symbolic", Gtk.IconSize.MENU))
        scroll.add(options)
        popup.add(scroll)
        scroll.show_all()
        attach_menu(self, popup)
        self.set_active_id(selected)

    def _option(self, options, key, name, sample):
        button = Gtk.Button()
        button.get_style_context().add_class("theme-option")
        button.get_accessible().set_name(name)
        button.connect("clicked", self._select, key)
        row = Gtk.Box(spacing=12)
        row.add(sample)
        row.pack_start(Gtk.Label(label=name, xalign=0), True, True, 0)
        check = Gtk.Image.new_from_icon_name("object-select-symbolic", Gtk.IconSize.MENU)
        check.set_no_show_all(True)
        row.add(check)
        button.add(row)
        options.add(button)
        self._options[key] = (button, check)

    def _select(self, _button, key):
        self.get_popover().popdown()
        if self._selected != key:
            self.set_active_id(key)
            if self._choose:
                self._choose(key)

    def set_active_id(self, key: str):
        key = theme_preference(key)
        self._selected = key if key in THEMES else "auto"
        for name, (button, check) in self._options.items():
            selected = name == self._selected
            check.set_visible(selected)
            button.get_accessible().set_description("Selected" if selected else "")
            context = button.get_style_context()
            if selected:
                context.add_class("current")
            else:
                context.remove_class("current")
        label = THEMES[key].name if key in THEMES else "Follow system"
        if self._label is not None:
            self._swatch.set_visible(key in THEMES)
            if key in THEMES:
                self._swatch.theme = THEMES[key]
                self._swatch.queue_draw()
            self._label.set_text(label)
        self.get_accessible().set_name(f"Theme, {label}")
        self.set_tooltip_text(f"Theme · {label} (Ctrl+T to cycle)")

    def get_active_id(self) -> str:
        return self._selected
