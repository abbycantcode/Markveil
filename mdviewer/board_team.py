"""Activity lanes from real messages. Lines represent explicit replies only."""

from __future__ import annotations

from collections import Counter
from datetime import datetime
from math import hypot, tau
from zlib import crc32

import gi

from mdviewer.board_art import CRANE, FOLDS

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


def _mark(cr, state, x, y, radius):
    """The same state shapes at conversation, summary and chart scales."""
    cr.save()
    cr.translate(x, y)
    cr.scale(radius, radius)
    cr.set_line_width(.27)
    if state in ("working", "blocked", "idle"):
        cr.arc(0, 0, .84, 0, tau)
        cr.stroke()
        if state == "working":
            cr.move_to(0, 0)
            cr.arc(0, 0, .52, -.25 * tau, .35 * tau)
            cr.close_path()
            cr.fill()
        elif state == "blocked":
            cr.rectangle(-.48, -.14, .96, .28)
            cr.fill()
    elif state == "done":
        cr.set_line_width(.33)
        cr.move_to(-.92, -.06)
        cr.line_to(-.25, .61)
        cr.line_to(.95, -.68)
        cr.stroke()
    else:
        cr.arc(0, 0, .72, 0, tau)
        cr.fill()
    cr.restore()


def _state_icon(state, size):
    icon = Gtk.DrawingArea(width_request=size, height_request=size, valign=Gtk.Align.CENTER)

    def paint(widget, cr):
        style = widget.get_style_context()
        Gdk.cairo_set_source_rgba(cr, style.get_color(style.get_state()))
        _mark(cr, state, size / 2, size / 2, size / 2)

    icon.connect("draw", paint)
    return styled(icon, "board-status-symbol", state)


def badge(state):
    box = styled(Gtk.Box(spacing=4, valign=Gtk.Align.CENTER), "work-state", state)
    box.add(_state_icon(state, 12))
    box.add(label(state.capitalize()))
    return box


def avatar(row, size=36):
    """Stable session artwork across conversations, themes and the team list."""
    key = crc32("/".join(_identity(row)).encode())
    faces = CRANE if row["kind"] == "human" else FOLDS[(key >> 16) % len(FOLDS)]
    drawing = Gtk.DrawingArea(width_request=size, height_request=size, valign=Gtk.Align.START)
    full = f'{row["name"]} · {row["instance"]} · {row["kind"]} · {row["source"]}'
    drawing.set_tooltip_text(full)
    drawing.get_accessible().set_name(full)

    def paint(widget, cr):
        style = widget.get_style_context()
        Gtk.render_background(style, cr, 0, 0, size, size)
        color = style.get_color(style.get_state())
        cr.translate(size / 8, size / 8)
        cr.scale(size / 32, size / 32)
        for points, opacity in zip(faces, (1, .7, .45, .82)):
            color.alpha = opacity
            Gdk.cairo_set_source_rgba(cr, color)
            cr.move_to(*points[:2])
            for x, y in zip(points[2::2], points[3::2]):
                cr.line_to(x, y)
            cr.close_path()
            cr.fill()

    drawing.connect("draw", paint)
    return styled(drawing, "board-avatar", row["kind"], f"paper-{(key >> 8) % 6}")


class Activity(Gtk.Box):
    """The latest posts in order, with one lane per participating session."""

    def __init__(self, theme, inspect, jump):
        super().__init__(spacing=6)
        styled(self, "board-activity")
        self.posts = []
        self.lanes = []
        self.expanded = False
        self._height_limit = 384
        self.lane_height = 30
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

    def set_expanded(self, expanded):
        """Pan a dense timeline without moving its labels or the selected post."""
        self.expanded = expanded
        self.lanes = []
        if expanded:
            self.remove(self.names)
            self.remove(self.area)
            self._vertical = Gtk.ScrolledWindow()
            self._vertical.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
            track = Gtk.Box(spacing=8)
            self._vertical.add(track)
            track.add(self.names)
            self._horizontal = Gtk.ScrolledWindow()
            self._horizontal.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.NEVER)
            self._horizontal.add(self.area)
            track.pack_start(self._horizontal, True, True, 0)
            self.pack_start(self._vertical, True, True, 0)
            # The viewport can shrink without changing the canvas size.
            self._vertical.connect_after("size-allocate", self._reveal)
            self._vertical.connect("map", self._reveal)
            self._vertical.show_all()
        else:
            self.names.get_parent().remove(self.names)
            self.area.get_parent().remove(self.area)
            self._vertical.destroy()
            self._vertical = self._horizontal = None
            self.pack_start(self.names, False, False, 0)
            self.pack_start(self.area, True, True, 0)

    def set_height_limit(self, limit):
        if limit != self._height_limit:
            self._height_limit = limit
            self.set_lane_height(self.lane_height)

    def _reveal(self, *_):
        if not self.expanded or not self.selection or not self.lanes or not self.area.get_mapped():
            return
        point = self._positions().get(self.selection)
        if point:
            x, y = point
            self._horizontal.get_hadjustment().clamp_page(x - 22, x + 22)
            half = self.area.get_allocated_height() / len(self.lanes) / 2
            self._vertical.get_vadjustment().clamp_page(y - half, y + half)

    def update(self, rows, theme, reset=False):
        self.theme = theme
        self.posts = rows[-36:] if self.expanded else rows[-12:]
        lanes = list(dict.fromkeys(map(_identity, self.posts)))
        if lanes != self.lanes:
            self.lanes = lanes
            for child in self.names.get_children():
                child.destroy()
            for source, name, instance in lanes:
                full = f"{name} · {instance} · {source}"
                text = f"{name} · {instance}" if sum(n == name for _, n, _ in lanes) > 1 else name
                if sum((n, i) == (name, instance) for _, n, i in lanes) > 1:
                    text = full
                if self.expanded:
                    session = next(r for r in self.posts if _identity(r) == (source, name, instance))
                    lane = styled(Gtk.Box(spacing=7), "board-lane")
                    glyph = avatar(session, size=26)
                    glyph.set_valign(Gtk.Align.CENTER)
                    lane.add(glyph)
                    names = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, valign=Gtk.Align.CENTER)
                    names.add(caption(name, "board-author", max_width_chars=1))
                    names.add(identity_label(instance, full_name=full, max_width_chars=1))
                    lane.pack_start(names, True, True, 0)
                    self.names.add(lane)
                else:
                    self.names.add(identity_label(text, full_name=full, max_width_chars=1))
            self.names.show_all()
        self.set_lane_height(self.lane_height)
        selected = (next((r for r in self.posts if r["id"] == self.selection), None)
                    if self._pinned and not reset else None)
        self._select(selected or (self.posts[-1] if self.posts else None), pin=bool(selected))

    def set_lane_height(self, height):
        self.lane_height = height
        if self.expanded:
            count = max(1, len(self.lanes))
            lane = max(54, min(66, self._height_limit // count))
            total = lane * count
            self._vertical.set_size_request(-1, min(total, self._height_limit // lane * lane))
            self.area.set_size_request(26 * len(self.posts) + 20, total)
        else:
            self.area.set_size_request(-1, max(30, height * len(self.lanes)))

    def do_size_allocate(self, allocation):
        # At the minimum panel width, a dozen points still need distinct positions.
        width = max(66, min(allocation.width // 3, allocation.width - 126, 180 if self.expanded else 200))
        self.names.set_size_request(width, -1)
        Gtk.Box.do_size_allocate(self, allocation)

    def _positions(self):
        width = self.area.get_allocated_width()
        lane_height = self.area.get_allocated_height() / max(1, len(self.lanes))
        inset = 23 if self.expanded else 12
        span = max(1, width - 2 * inset)
        return {
            row["id"]: (inset + span * (i / (len(self.posts) - 1) if len(self.posts) > 1 else .5),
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
        for lane, widget in zip(self.lanes, self.names.get_children()):
            style = widget.get_style_context()
            if row and lane == _identity(row):
                style.add_class("board-current-lane")
            else:
                style.remove_class("board-current-lane")
        self.area.get_accessible().set_name(name)
        self._inspect(row)
        self._reveal()
        self.area.queue_draw()

    def _hit(self, x, y):
        if not self.posts:
            return None
        positions = self._positions()

        def distance(row):
            left, top = positions[row["id"]]
            return hypot(left - x, top - y)

        row = min(self.posts, key=distance)
        return row if distance(row) <= (17 if self.expanded else 10) else None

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
        if self.selection in positions:
            x, y = positions[self.selection]
            ink(t.accent, .075)
            band = lane_height - (12 if self.expanded else 4)
            cr.rectangle(0, y - band / 2, width, band)
            cr.fill()
            if self.expanded:
                ink(t.accent, .30)
                cr.set_line_width(1)
                cr.set_dash([3, 4])
                cr.move_to(x, 0)
                cr.line_to(x, area.get_allocated_height())
                cr.stroke()
        ink(t.muted, .32)
        cr.set_line_width(1)
        cr.set_dash([1, 3])
        for i in range(len(self.lanes)):
            y = round((i + .5) * lane_height) + .5
            cr.move_to(0, y)
            cr.line_to(width, y)
            cr.stroke()
        cr.set_dash([])

        for row in self.posts:
            parent = positions.get(row["reply_to"])
            if parent is None:
                continue
            x, y = positions[row["id"]]
            selected = self.selection in (row["id"], row["reply_to"])
            ink(t.accent if selected else t.muted, 1 if selected else .62)
            cr.set_line_width((2.8 if self.expanded else 2) if selected else 1.5)
            cr.move_to(*parent)
            mid = (parent[0] + x) / 2
            lift = min(32 if self.expanded else 14, (x - parent[0]) / 2) if parent[1] == y else 0
            cr.curve_to(mid, parent[1] - lift, mid, y - lift, x, y)
            cr.stroke()

        colors = {"working": t.note_fg, "blocked": t.caution_fg, "done": t.tip_fg}
        for row in self.posts:
            x, y = positions[row["id"]]
            selected = row["id"] == self.selection
            # Crowded lanes shrink independently. Keep lone markers legible
            # even when twelve posts share the horizontal axis.
            nearest = min((abs(px - x) for px, py in positions.values() if py == y and x != px), default=36)
            radius = min(10 if self.expanded else 7, nearest * .43)
            ink(t.bg if self.expanded else t.surface)
            cr.arc(x, y, radius + .5, 0, tau)
            cr.fill()
            if selected or row["id"] == self.hovered:
                ink(t.accent, .18)
                cr.arc(x, y, radius + 4, 0, tau)
                cr.fill_preserve()
                ink(t.accent)
                cr.set_line_width(2.5 if area.has_focus() and selected else 1.4)
                cr.stroke()
            state = row["state"]
            ink(colors.get(state, t.heading if selected else t.muted))
            _mark(cr, state, x, y, radius)
        return False


class _Participant(Gtk.ToggleButton):
    """Show the last reported task, with keyboard-accessible session details."""

    def __init__(self, member, *, duplicate):
        super().__init__(relief=Gtk.ReliefStyle.NONE)
        styled(self, "board-member")
        self.identity = _identity(member)
        item = Gtk.Box(spacing=8)
        self.add(item)
        item.add(avatar(member, size=28))
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3)
        item.pack_start(box, True, True, 0)
        title = Gtk.Box(spacing=5)
        title.pack_start(caption(member["name"], "board-author"), True, True, 0)
        if member["state"]:
            title.add(badge(member["state"]))
        arrow = styled(Gtk.Image(), "board-topic-icon")
        title.add(arrow)
        box.add(title)
        # Don't make identically named sessions indistinguishable while collapsed.
        if duplicate:
            box.add(identity_label(f'{member["instance"]} · {member["source"]}'))

        body = member["task"] or member["text"]
        summary = caption(body, "board-trace-text", wrap=True)
        summary.set_ellipsize(Pango.EllipsizeMode.END)
        box.add(summary)
        details = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3, margin_top=3)
        box.add(details)
        description = f'{member["instance"]} · {member["kind"]} · {member["source"]}'
        details.add(caption(description, "board-meta", wrap=True))
        if member["reply_to"]:
            reply = f'Reply to {member["reply_name"]} · {member["reply_instance"]}'
            details.add(caption(reply, "board-meta", wrap=True))
        stamp = timestamp(member["updated"] or member["sent"])
        total = member["total"]
        count = f'{stamp} · {total} post' + ("s" if total != 1 else "")
        details.add(caption(count, "board-meta", wrap=True))
        details.show_all()
        details.set_no_show_all(True)

        def disclose(button):
            expanded = button.get_active()
            summary.set_lines(-1 if expanded else 2)
            arrow.set_from_icon_name("pan-up-symbolic" if expanded else "pan-down-symbolic", Gtk.IconSize.MENU)
            details.set_visible(expanded)

        disclose(self)
        self.connect("toggled", disclose)
        info = f'{member["name"]} · {description}'
        self.set_tooltip_text(f"{info}\n{count}\n{body}")
        state = member["state"].capitalize() or "Message"
        self.get_accessible().set_name(f"{info} · {state} · {body}")
        self.get_accessible().set_description("Toggle session details")


class TeamPanel(Gtk.Box):
    def __init__(self, theme, jump):
        super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=10, margin=14)
        self._members = self._rows = None
        self._board = None
        self._compact = False
        self._expanded = False
        self._inspected = None
        self._jump = jump
        self.summary = styled(Gtk.Box(spacing=3), "board-team-summary")
        self.counts = {}
        for state in ("working", "blocked", "done"):
            stat = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2), state)
            self.counts[state] = caption("0", "board-stat-count")
            total = Gtk.Box(spacing=6, halign=Gtk.Align.CENTER)
            total.add(_state_icon(state, 16))
            total.add(self.counts[state])
            stat.add(total)
            stat.add(label(state.capitalize(), "board-stat-label", halign=Gtk.Align.CENTER))
            self.summary.pack_start(stat, True, True, 0)
        self.add(self.summary)

        self.empty = caption("Participants appear here when they post.", "board-meta", wrap=True)
        self.add(self.empty)
        self.activity_title = caption("Reply timeline", "board-section")
        self.add(self.activity_title)
        self.graph = Activity(theme, self._inspect, self._jump)
        self.add(self.graph)
        self.legend = caption("Oldest to newest  ·  Lines link replies", "board-meta", wrap=True)
        self.add(self.legend)
        self.trace_nav = styled(Gtk.Box(spacing=8), "trace-nav")
        self.trace_index = caption("", "board-meta")
        self.trace_nav.pack_start(self.trace_index, True, True, 0)
        for name, icon, delta in (("Previous post", "previous", -1), ("Next post", "next", 1)):
            step = styled(Gtk.Button.new_from_icon_name(f"go-{icon}-symbolic", Gtk.IconSize.MENU),
                          "board-quiet", "board-icon")
            step.get_accessible().set_name(name)
            step.set_tooltip_text(name)
            step.connect("clicked", lambda _, n=delta: self._step(n))
            self.trace_nav.add(step)
        self.add(self.trace_nav)
        self.trace_nav.show_all()
        self.trace_nav.set_no_show_all(True)
        self.trace_nav.hide()

        self.detail = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=3), "board-trace-detail")
        title = Gtk.Box(spacing=4)
        self.post_title = caption("", "board-author")
        self.post_meta = caption("", "board-meta")
        title.pack_start(self.post_title, True, True, 0)
        title.add(self.post_meta)
        self.show_post = styled(Gtk.Button(relief=Gtk.ReliefStyle.NONE), "board-quiet", "board-icon")
        self.show_post.set_image(Gtk.Image.new_from_icon_name("markveil-board-jump-symbolic", Gtk.IconSize.MENU))
        self.show_post.set_tooltip_text("Show in conversation")
        self.show_post.get_accessible().set_name("Show in conversation")
        self.show_post.connect("clicked", lambda _b: self._jump(self.graph.selection))
        title.add(self.show_post)
        self.detail.add(title)
        self.post_reply = caption("", "board-meta")
        self.detail.add(self.post_reply)
        self.post_text = caption("", "board-trace-text", wrap=True, selectable=True)
        self.post_text.set_ellipsize(Pango.EllipsizeMode.END)
        self.post_text.set_lines(3)
        self.detail.add(self.post_text)
        self.add(self.detail)
        self.roster = styled(Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2), "board-roster")
        self.add(self.roster)
        for widget in (self.summary, self.empty, self.activity_title, self.graph, self.legend, self.detail,
                       self.roster, self.post_reply):
            widget.show_all()
            widget.set_no_show_all(True)

    def _step(self, delta):
        posts = self.graph.posts
        if not posts:
            return
        index = next(i for i, row in enumerate(posts) if row["id"] == self.graph.selection)
        self.graph._select(posts[(index + delta) % len(posts)], pin=True)

    def set_expanded(self, expanded, container):
        """Reuse the live chart and roster. Only their placement and scale change."""
        self._expanded = expanded
        self.graph.set_expanded(expanded)
        self._inspected = None
        style = container.get_style_context()
        if expanded:
            style.add_class("board-focus-view")
        else:
            style.remove_class("board-focus-view")
        self.roster.get_parent().remove(self.roster)
        if not expanded:
            self.roster.set_size_request(-1, -1)
        (container if expanded else self).pack_start(self.roster, False, True, 0)
        self.post_text.set_lines(-1 if expanded else 3)
        self.post_text.set_ellipsize(Pango.EllipsizeMode.NONE if expanded else Pango.EllipsizeMode.END)
        self.legend.set_text("Left and right to inspect  ·  Enter to show in conversation" if expanded else
                             "Oldest to newest  ·  Lines link replies")
        self.graph.update(self._rows or [], self.graph.theme)
        self.trace_nav.set_visible(expanded and bool(self.graph.posts))

    def set_compact(self, compact):
        # On laptop screens tighten the gaps, keeping type sizes and task text.
        if self._compact == compact:
            return
        self._compact = compact
        self.set_spacing(7 if compact else 10)
        self.set_margin_top(6 if compact else 14)
        self.graph.set_lane_height(26 if compact else 30)
        context = self.get_style_context()
        if compact:
            context.add_class("compact-activity")
        else:
            context.remove_class("compact-activity")

    def _inspect(self, row):
        self.detail.set_visible(bool(row))
        if self._expanded and row:
            posts = self.graph.posts
            position = posts.index(row) + 1
            start, end = timestamp(posts[0]["sent"]), timestamp(posts[-1]["sent"])
            span = start if start == end else f"{start} – {end}"
            self.trace_index.set_text(f"Post {position} of {len(posts)}  ·  {span}")
        if row == self._inspected:
            return
        self._inspected = row
        if not row:
            return
        self.post_title.set_text(row["name"])
        self.post_title.set_tooltip_text(row["name"])
        state = row["state"].capitalize() or "Message"
        meta = f'{state} · {timestamp(row["sent"])} · {row["instance"]} · {row["source"]}'
        self.post_meta.set_text(meta if self._expanded else timestamp(row["sent"]))
        self.post_meta.get_accessible().set_name(meta)
        self.post_meta.set_tooltip_text(meta)
        if row["reply_to"]:
            reply = f'↳ Reply to {row["reply_name"]} · {row["reply_instance"]}'
            self.post_reply.set_text(f'Reply to {row["reply_name"]}')
            self.post_reply.get_accessible().set_name(reply)
            self.post_reply.set_tooltip_text(reply)
        self.post_reply.set_visible(bool(row["reply_to"]))
        self.post_text.set_text(row["text"])
        self.post_text.set_tooltip_text(row["text"])

    def update(self, board_id, members, rows, theme):
        changed = board_id != self._board
        self._board = board_id
        recent = rows[-36:]
        if changed or self._rows != recent or self.graph.theme != theme:
            self._rows = recent
            self.graph.update(rows, theme, reset=changed)

        for widget in (self.activity_title, self.graph, self.legend):
            widget.set_visible(bool(recent))
        self.trace_nav.set_visible(self._expanded and bool(recent))
        self.summary.set_visible(bool(members))
        self.roster.set_visible(bool(members))
        self.empty.set_visible(not members)
        if changed or self._members != members:
            self._members = members
            for state, counter in self.counts.items():
                total = sum(member["state"] == state for member in members)
                counter.set_text(str(total))
                counter.get_accessible().set_name(f"{total} {state}")
            self._populate_roster(members, changed)

    def _populate_roster(self, members, changed):
        expanded = set()
        focus = None
        for child in self.roster.get_children():
            if not changed and isinstance(child, _Participant):
                if child.get_active():
                    expanded.add(child.identity)
                if child.is_focus():
                    focus = child.identity
            child.destroy()
        groups = {}
        names = Counter(member["name"] for member in members)
        for member in members:
            groups.setdefault(member["team"], []).append(member)

        for group, participants in groups.items():
            heading = styled(Gtk.Box(spacing=8), "board-team-name")
            heading.pack_start(caption(group or "Participants", "board-section"), True, True, 0)
            heading.add(label(str(len(participants)), "board-meta"))
            self.roster.add(heading)
            heading.show_all()
            for member in participants:
                item = _Participant(member, duplicate=names[member["name"]] > 1)
                item.set_active(item.identity in expanded)
                self.roster.add(item)
                item.show_all()
                if item.identity == focus:
                    item.grab_focus()
