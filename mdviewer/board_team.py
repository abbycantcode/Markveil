"""Activity lanes from real messages. Lines represent explicit replies only."""

from __future__ import annotations

from datetime import datetime
from itertools import groupby

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gdk, Gtk, Pango  # noqa: E402


def styled(widget, *classes):
    for name in classes:
        widget.get_style_context().add_class(name)
    return widget


def label(text, *classes, **kwargs):
    widget = Gtk.Label(label=text, **kwargs)
    # Initialize the accessible on GTK's side before AT-SPI discovers this
    # short-lived label. Otherwise the bridge can keep a stale cache entry.
    widget.get_accessible()
    return styled(widget, *classes)


def caption(text, *classes, wrap=False, **kwargs):
    widget = label(text, *classes, xalign=0, **kwargs)
    if wrap:
        widget.set_line_wrap(True)
        widget.set_line_wrap_mode(Pango.WrapMode.WORD_CHAR)
        widget.set_max_width_chars(1)
    else:
        widget.set_ellipsize(Pango.EllipsizeMode.END)
        widget.set_single_line_mode(True)
        widget.set_tooltip_text(text)
    return widget


def identity_label(text, *, full_name=None, **kwargs):
    # Instance names often differ only by the machine or account suffix.
    label = caption(text, "board-meta", **kwargs)
    label.set_ellipsize(Pango.EllipsizeMode.MIDDLE)
    label.set_tooltip_text(full_name or text)
    label.get_accessible().set_name(full_name or text)
    return label


def timestamp(seconds):
    when = datetime.fromtimestamp(seconds)
    return when.strftime("%H:%M" if when.date() == datetime.now().date() else "%d %b · %H:%M")


def _identity(row):
    return row["source"], row["name"], row["instance"]


def badge(state):
    return label(state.capitalize(), "work-state", state, valign=Gtk.Align.CENTER)


class Activity(Gtk.Box):
    """The last twelve posts, oldest at left, one lane per active instance."""

    def __init__(self, rows, theme):
        super().__init__(spacing=8)
        self.posts = rows[-12:]
        self.lanes = list(dict.fromkeys(map(_identity, self.posts)))
        self.theme = theme
        self.names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, homogeneous=True)
        self.pack_start(self.names, False, False, 0)
        for source, name, instance in self.lanes:
            text = f"{name} · {instance}"
            full = f"{text} · {source}"
            if sum((n, i) == (name, instance) for _, n, i in self.lanes) > 1:
                text = full
            self.names.add(identity_label(text, full_name=full, max_width_chars=1))
        area = Gtk.DrawingArea(height_request=28 * len(self.lanes))
        description = "\n".join(
            f'#{m["id"]}  {m["name"]} · {m["instance"]}'
            + (f' → {m["reply_name"]} · {m["reply_instance"]}' if m["reply_to"] else "")
            for m in self.posts
        )
        area.get_accessible().set_name("Recent messages and replies")
        area.get_accessible().set_description(description)
        area.set_tooltip_text(description)
        area.connect("draw", self._draw)
        self.pack_start(area, True, True, 0)

    def do_size_allocate(self, allocation):
        # Keep room for all twelve dots while longer labels gain space in a wide panel.
        width = max(72, min(allocation.width // 2, allocation.width - 130, 320))
        self.names.set_size_request(width, -1)
        Gtk.Box.do_size_allocate(self, allocation)

    def _draw(self, area, cr):
        def ink(value):
            color = Gdk.RGBA()
            color.parse(value)
            Gdk.cairo_set_source_rgba(cr, color)

        t = self.theme
        width = area.get_allocated_width()
        height = area.get_allocated_height() / len(self.lanes)
        ink(t.border_strong)
        cr.set_line_width(1)
        for i in range(len(self.lanes)):
            y = (i + 0.5) * height
            cr.move_to(0, y)
            cr.line_to(width, y)
            cr.stroke()
        positions = {}
        for i, row in enumerate(self.posts):
            x = 7 + (width - 14) * i / max(1, len(self.posts) - 1)
            y = (self.lanes.index(_identity(row)) + 0.5) * height
            positions[row["id"]] = x, y
            if parent := positions.get(row["reply_to"]):
                ink(t.accent)
                cr.set_line_width(1.6)
                cr.move_to(*parent)
                mid = (parent[0] + x) / 2
                cr.curve_to(mid, parent[1], mid, y, x, y)
                cr.stroke()
        colors = {"blocked": t.caution_fg, "done": t.tip_fg, "working": t.accent}
        for row in self.posts:
            ink(colors.get(row["state"], t.muted))
            cr.arc(*positions[row["id"]], 4, 0, 6.284)
            cr.fill()
        return False


def populate_team(panel, members, rows, theme):
    for child in panel.get_children():
        child.destroy()
    panel.add(caption(f"Team activity  ·  {len(members)}", "board-heading"))
    if not members:
        panel.add(caption("Participants appear here when they post.", "muted-label", wrap=True))
    else:
        panel.add(Activity(rows, theme))
        panel.add(caption("Recent posts, left to right. Lines link replies.", "board-meta", wrap=True))
        for group, entries in groupby(members, lambda entry: entry["team"]):
            panel.add(caption(group or "Participants", "board-section", margin_top=10))
            for member in entries:
                box = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4), "member")
                title = Gtk.Box(spacing=6)
                title.pack_start(caption(member["name"], "board-author"), True, True, 0)
                if member["state"]:
                    title.add(badge(member["state"]))
                box.add(title)
                detail = f'{member["instance"]} · {member["kind"]} · {member["source"]}'
                box.add(identity_label(detail, full_name=f'{member["name"]} · {detail}'))
                body = member["task"] or member["text"]
                summary = caption(body, wrap=True)
                summary.set_ellipsize(Pango.EllipsizeMode.END)
                summary.set_lines(3)
                summary.set_tooltip_text(body)
                box.add(summary)
                if member["reply_to"]:
                    box.add(caption(f'↳ {member["reply_name"]} · {member["reply_instance"]}', "board-meta"))
                stamp = timestamp(member["updated"] or member["sent"])
                box.add(caption(f'{stamp}   ·   {member["total"]} post' + ("s" if member["total"] != 1 else ""),
                                "board-meta"))
                panel.add(box)
    panel.show_all()
