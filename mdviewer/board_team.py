"""Activity lanes from real messages. Lines represent explicit replies only."""

from __future__ import annotations

from datetime import datetime
from math import hypot, tau

import gi

gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
gi.require_version("Atk", "1.0")
from gi.repository import Atk, Gdk, Gtk, Pango  # noqa: E402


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


def avatar(name, kind, *, size=30):
    return label(name[0].upper(), "board-avatar", kind, valign=Gtk.Align.START,
                 width_request=size, height_request=size)


class Activity(Gtk.Box):
    """The latest posts in order, with one lane per participating session."""

    def __init__(self, theme, inspect, jump):
        super().__init__(spacing=6)
        styled(self, "board-activity")
        self.posts = []
        self.lanes = []
        self.selection = None
        self._pinned = False
        self.hovered = None
        self.theme = theme
        self._inspect, self._jump = inspect, jump
        self.names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, homogeneous=True)
        self.pack_start(self.names, False, False, 0)
        self.area = Gtk.DrawingArea(can_focus=True, has_tooltip=True)
        self.area.get_accessible().set_role(Atk.Role.CHART)
        self.area.get_accessible().set_name("Recent messages and replies")
        self.area.get_accessible().set_description(
            "Use Left and Right to inspect posts. Press Enter to show the selected message."
        )
        self.area.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.POINTER_MOTION_MASK |
                             Gdk.EventMask.LEAVE_NOTIFY_MASK)
        self.area.connect("draw", self._draw)
        self.area.connect("button-press-event", self._press)
        self.area.connect("motion-notify-event", self._motion)
        self.area.connect("leave-notify-event", self._leave)
        self.area.connect("key-press-event", self._key)
        self.area.connect("query-tooltip", self._tooltip)
        self.area.connect("focus-in-event", self._focus)
        self.area.connect("focus-out-event", self._focus)
        self.pack_start(self.area, True, True, 0)

    def update(self, rows, theme, reset=False):
        self.theme = theme
        self.posts = rows[-12:]
        lanes = list(dict.fromkeys(map(_identity, self.posts)))
        if lanes != self.lanes:
            self.lanes = lanes
            for child in self.names.get_children():
                child.destroy()
            for source, name, instance in lanes:
                text = f"{name} · {instance}"
                full = f"{text} · {source}"
                if sum((n, i) == (name, instance) for _, n, i in lanes) > 1:
                    text = full
                self.names.add(identity_label(text, full_name=full, max_width_chars=1))
            self.names.show_all()
        self.area.set_size_request(-1, max(25, 25 * len(lanes)))
        selected = (next((r for r in self.posts if r["id"] == self.selection), None)
                    if self._pinned and not reset else None)
        self._select(selected or (self.posts[-1] if self.posts else None), pin=bool(selected))

    def do_size_allocate(self, allocation):
        # At the minimum panel width, a dozen points still need distinct positions.
        width = max(66, min(allocation.width * 2 // 5, allocation.width - 126, 240))
        self.names.set_size_request(width, -1)
        Gtk.Box.do_size_allocate(self, allocation)

    def _positions(self):
        width = self.area.get_allocated_width()
        lane_height = self.area.get_allocated_height() / max(1, len(self.lanes))
        span = max(1, width - 18)
        return {
            row["id"]: (9 + span * i / max(1, len(self.posts) - 1),
                        (self.lanes.index(_identity(row)) + 0.5) * lane_height)
            for i, row in enumerate(self.posts)
        }

    @staticmethod
    def _describe(row):
        state = row["state"].capitalize() or "Message"
        return (f'{row["name"]} · {row["instance"]} · {row["source"]} · {state} · '
                f'{timestamp(row["sent"])}\n{row["text"]}')

    def _select(self, row, *, pin):
        self._pinned = pin
        self.selection = row["id"] if row else None
        name = "Recent messages and replies"
        if row:
            state = row["state"].capitalize() or "Message"
            name += f'. Selected {state} from {row["name"]} · {row["instance"]} · {row["source"]}'
        self.area.get_accessible().set_name(name)
        self._inspect(row)
        self.area.queue_draw()

    def _hit(self, x, y):
        if not self.posts:
            return None
        positions = self._positions()

        def distance(row):
            left, top = positions[row["id"]]
            return hypot(left - x, top - y)

        row = min(self.posts, key=distance)
        return row if distance(row) <= 10 else None

    def _press(self, area, event):
        row = self._hit(event.x, event.y) if event.button == 1 else None
        if row:
            area.grab_focus()
            self._select(row, pin=True)
            if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
                self._jump(row["id"])
        return bool(row)

    def _motion(self, _area, event):
        row = self._hit(event.x, event.y)
        hovered = row["id"] if row else None
        if hovered != self.hovered:
            self.hovered = hovered
            self.area.queue_draw()
        return False

    def _leave(self, *_):
        self.hovered = None
        self.area.queue_draw()
        return False

    def _focus(self, *_):
        self.area.queue_draw()
        return False

    def _key(self, _area, event):
        if not self.posts:
            return False
        index = next(i for i, row in enumerate(self.posts) if row["id"] == self.selection)
        if event.keyval in (Gdk.KEY_Return, Gdk.KEY_KP_Enter, Gdk.KEY_space):
            self._jump(self.selection)
            return True
        if event.keyval == Gdk.KEY_Left:
            index = max(0, index - 1)
        elif event.keyval == Gdk.KEY_Right:
            index = min(len(self.posts) - 1, index + 1)
        elif event.keyval == Gdk.KEY_Home:
            index = 0
        elif event.keyval == Gdk.KEY_End:
            index = len(self.posts) - 1
        else:
            return False
        self._select(self.posts[index], pin=True)
        return True

    def _tooltip(self, _area, x, y, keyboard, tooltip):
        row = (next((r for r in self.posts if r["id"] == self.selection), None)
               if keyboard else self._hit(x, y))
        if row:
            tooltip.set_text(self._describe(row))
        return bool(row)

    def _draw(self, area, cr):
        if not self.posts:
            return False

        def ink(value, opacity=1):
            color = Gdk.RGBA()
            color.parse(value)
            color.alpha *= opacity
            Gdk.cairo_set_source_rgba(cr, color)

        t = self.theme
        width = area.get_allocated_width()
        lane_height = area.get_allocated_height() / len(self.lanes)
        positions = self._positions()
        ink(t.border, .85)
        cr.set_line_width(1)
        for i in range(len(self.lanes)):
            y = round((i + .5) * lane_height) + .5
            cr.move_to(0, y)
            cr.line_to(width, y)
            cr.stroke()

        for row in self.posts:
            parent = positions.get(row["reply_to"])
            if parent is None:
                continue
            x, y = positions[row["id"]]
            selected = self.selection in (row["id"], row["reply_to"])
            ink(t.accent, .94 if selected else .48)
            cr.set_line_width(1.8 if selected else 1.2)
            cr.move_to(*parent)
            mid = (parent[0] + x) / 2
            lift = min(9, (x - parent[0]) / 3) if parent[1] == y else 0
            cr.curve_to(mid, parent[1] - lift, mid, y - lift, x, y)
            cr.stroke()

        colors = {"working": t.note_fg, "blocked": t.caution_fg, "done": t.tip_fg}
        for row in self.posts:
            x, y = positions[row["id"]]
            selected = row["id"] == self.selection
            if selected or row["id"] == self.hovered:
                ink(t.accent_soft)
                cr.arc(x, y, 8, 0, tau)
                cr.fill_preserve()
                ink(t.accent)
                cr.set_line_width(1.8 if area.has_focus() and selected else 1)
                cr.stroke()
            state = row["state"]
            ink(colors.get(state, t.muted))
            if state == "working":
                cr.move_to(x, y - 4.5)
                cr.line_to(x + 4.5, y)
                cr.line_to(x, y + 4.5)
                cr.line_to(x - 4.5, y)
                cr.close_path()
            elif state == "blocked":
                cr.rectangle(x - 3.5, y - 3.5, 7, 7)
            elif state == "done":
                cr.move_to(x - 3.4, y)
                cr.line_to(x - 1, y + 2.4)
                cr.line_to(x + 4, y - 3)
            else:
                cr.arc(x, y, 3.5, 0, tau)
            if state in ("idle", "done"):
                cr.set_line_width(1.7)
                cr.stroke()
            else:
                cr.fill()
        return False


class TeamPanel(Gtk.Box):
    def __init__(self, theme, jump):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12, margin=14)
        self._members = self._rows = None
        self._board = None
        self._inspected = None
        self._jump = jump
        self.summary = styled(Gtk.Box(spacing=6, homogeneous=True), "board-team-summary")
        self.counts = {}
        for state, symbol in (("working", "◆"), ("blocked", "■"), ("done", "✓")):
            stat = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2), "board-team-stat", state)
            self.counts[state] = caption("0", "board-stat-count")
            total = Gtk.Box(spacing=5)
            total.add(label(symbol, "board-status-symbol"))
            total.add(self.counts[state])
            stat.add(total)
            stat.add(caption(state.capitalize(), "board-meta"))
            self.summary.add(stat)
        self.add(self.summary)

        self.empty = caption("Participants appear here when they post.", "board-meta", wrap=True)
        self.add(self.empty)
        self.activity_title = caption("Recent activity", "board-section")
        self.add(self.activity_title)
        self.graph = Activity(theme, self._inspect, self._jump)
        self.add(self.graph)
        self.legend = caption("Earlier to latest · Lines connect replies", "board-meta", wrap=True)
        self.add(self.legend)

        self.detail = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=5), "board-trace-detail")
        title = Gtk.Box(spacing=4)
        self.post_title = caption("", "board-author")
        title.pack_start(self.post_title, True, True, 0)
        self.show_post = styled(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "board-quiet", "board-icon")
        self.show_post.set_image(Gtk.Image.new_from_icon_name("go-jump-symbolic", Gtk.IconSize.MENU))
        self.show_post.set_tooltip_text("Show in conversation")
        self.show_post.get_accessible().set_name("Show in conversation")
        self.show_post.connect("clicked", lambda _b: self._jump(self.graph.selection))
        title.add(self.show_post)
        self.detail.add(title)
        self.post_meta = caption("", "board-meta")
        self.detail.add(self.post_meta)
        self.post_reply = caption("", "board-meta")
        self.detail.add(self.post_reply)
        self.post_text = caption("", "board-trace-text", wrap=True, selectable=True)
        self.post_text.set_ellipsize(Pango.EllipsizeMode.END)
        self.post_text.set_lines(3)
        self.detail.add(self.post_text)
        self.add(self.detail)
        self.roster = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        self.add(self.roster)
        for widget in (self.summary, self.empty, self.activity_title, self.graph, self.legend, self.detail,
                       self.roster, self.post_reply):
            widget.show_all()
            widget.set_no_show_all(True)

    def _inspect(self, row):
        self.detail.set_visible(bool(row))
        if row == self._inspected:
            return
        self._inspected = row
        if not row:
            return
        self.post_title.set_text(row["name"])
        self.post_title.set_tooltip_text(row["name"])
        state = row["state"].capitalize() or "Message"
        meta = f'{state} · {timestamp(row["sent"])} · {row["instance"]} · {row["source"]}'
        self.post_meta.set_text(meta)
        self.post_meta.set_tooltip_text(meta)
        if row["reply_to"]:
            reply = f'↳ Reply to {row["reply_name"]} · {row["reply_instance"]}'
            self.post_reply.set_text(reply)
            self.post_reply.set_tooltip_text(reply)
        self.post_reply.set_visible(bool(row["reply_to"]))
        self.post_text.set_text(row["text"])
        self.post_text.set_tooltip_text(row["text"])

    def update(self, board_id, members, rows, theme):
        changed = board_id != self._board
        self._board = board_id
        recent = rows[-12:]
        if changed or self._rows != recent or self.graph.theme != theme:
            self._rows = recent
            self.graph.update(rows, theme, reset=changed)

        for widget in (self.activity_title, self.graph, self.legend):
            widget.set_visible(bool(recent))
        self.summary.set_visible(bool(members))
        self.roster.set_visible(bool(members))
        self.empty.set_visible(not members)
        if changed or self._members != members:
            self._members = members
            for state, counter in self.counts.items():
                total = sum(member["state"] == state for member in members)
                counter.set_text(str(total))
                counter.get_accessible().set_name(f"{total} {state}")
            self._populate_roster(members)

    def _populate_roster(self, members):
        for child in self.roster.get_children():
            child.destroy()
        groups = {}
        for member in members:
            groups.setdefault(member["team"], []).append(member)

        for group, participants in groups.items():
            self.roster.add(caption(group or "Participants", "board-section", margin_top=4))
            for member in participants:
                item = styled(Gtk.Box(spacing=7), "board-member")
                item.add(avatar(member["name"], member["kind"], size=25))
                box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
                item.pack_start(box, True, True, 0)
                title = Gtk.Box(spacing=4)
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
                total = member["total"]
                box.add(caption(f'{stamp} · {total} post' + ("s" if total != 1 else ""), "board-meta"))
                self.roster.add(item)
        for child in self.roster.get_children():
            child.show_all()
