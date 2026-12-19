"""Board panels. Keep user preferences separate from temporary layout constraints."""

from __future__ import annotations

from gi.repository import Atk, Gdk, GLib, Gtk

from mdviewer.config import AppConfig, BOARD_LIST_MIN, BOARD_TEAM_MIN, BOARD_PANEL_MAX

_CHAT_MIN = 440
_GUTTER = 9
_BOTH = _CHAT_MIN + 2 * _GUTTER + BOARD_LIST_MIN + BOARD_TEAM_MIN


class _Divider(Gtk.EventBox):
    """Focusable drag target. A thin visible line has a wider hit area."""

    def __init__(self, name, panes, *, left):
        super().__init__(can_focus=True, width_request=_GUTTER)
        self.get_style_context().add_class("board-divider")
        self.get_accessible().set_role(Atk.Role.SEPARATOR)
        self.get_accessible().set_name(name)
        hint = "Drag or use the left and right arrow keys to resize. Double-click to reset."
        self.get_accessible().set_description(hint)
        self.set_tooltip_text(f"{name}. {hint}")
        self._panes = panes
        self._left = left
        self._direction = 1 if left else -1
        self._start = None
        self.add_events(Gdk.EventMask.BUTTON_PRESS_MASK | Gdk.EventMask.BUTTON_RELEASE_MASK
                        | Gdk.EventMask.BUTTON1_MOTION_MASK)
        self.connect("realize", self._realize)
        self.connect("unmap", self._cancel)
        self.connect("button-press-event", self._press)
        self.connect("motion-notify-event", self._motion)
        self.connect("button-release-event", self._release)
        self.connect("key-press-event", self._key)

    def _realize(self, *_):
        self.get_window().set_cursor(Gdk.Cursor.new_from_name(self.get_display(), "col-resize"))

    @property
    def width(self):
        return self._panes._left if self._left else self._panes._right

    def _press(self, _, event):
        if event.button != 1:
            return False
        self.grab_focus()
        if event.type == Gdk.EventType.DOUBLE_BUTTON_PRESS:
            self._start = None
            defaults = AppConfig()
            width = defaults.board_list_width if self._left else defaults.board_team_width
            self._panes._resize(self._left, width)
        else:
            self._start = event.x_root, self.width
        return True

    def _motion(self, _, event):
        if self._start is None:
            return False
        x, original = self._start
        target = original + self._direction * round(event.x_root - x)
        self._panes._resize(self._left, target, save=False)
        return True

    def _release(self, _, event):
        if event.button != 1:
            return False
        if self._start and self._start[1] != self.width:
            self._panes._commit_width(self._left)
        self._start = None
        return True

    def _cancel(self, *_):
        start, self._start = self._start, None
        if start and self.get_mapped():
            self._panes._resize(self._left, start[1], save=False)

    def _key(self, _, event):
        if self._start:
            if event.keyval == Gdk.KEY_Escape:
                self._cancel()
                return True
            return False
        step = 1 if event.state & Gdk.ModifierType.SHIFT_MASK else 12
        targets = {
            Gdk.KEY_Left: self.width - self._direction * step,
            Gdk.KEY_Right: self.width + self._direction * step,
            Gdk.KEY_Home: 0,
            Gdk.KEY_End: BOARD_PANEL_MAX,
        }
        if event.keyval not in targets:
            return False
        self._panes._resize(self._left, targets[event.keyval])
        return True


class BoardPanes(Gtk.Box):
    """In compact layouts a side panel can temporarily replace the other or the chat."""

    def __init__(self, sidebar, chat, team, boards_button, team_button, config, save, *,
                 fit_content, focus_activity):
        super().__init__()
        self.sidebar, self.chat, self.team = sidebar, chat, team
        self.boards_button, self.team_button = boards_button, team_button
        self.config = config or AppConfig()
        self._save = save
        self._fit_content = fit_content
        self._on_focus_activity = focus_activity
        self._width = 0
        self._temporary = None
        self.expanded = False
        self._syncing = False
        self._left = self._right = 0
        self._back_buttons = ()
        self.left_handle = _Divider("Board list width", self, left=True)
        self.right_handle = _Divider("Team width", self, left=False)
        for widget in (sidebar, self.left_handle, chat, self.right_handle, team):
            self.pack_start(widget, widget is chat, True, 0)
        self.boards_button.connect("toggled", self._toggle, "boards")
        self.team_button.connect("toggled", self._toggle, "team")
        self.connect("key-press-event", self._key)

    def set_back_buttons(self, boards, team):
        self._back_buttons = (boards, team)
        for back, toggle in zip(self._back_buttons, (self.boards_button, self.team_button)):
            back.set_no_show_all(True)
            back.connect("clicked", lambda _button, target=toggle: self._return(target))

    def do_get_preferred_width(self):
        # The window must be able to shrink before panels fold.
        # Leave room for the 55 px rail until its next allocation hides it.
        return 260, max(320, Gtk.Box.do_get_preferred_width(self)[1])

    def do_get_preferred_width_for_height(self, height):
        return self.do_get_preferred_width()

    def do_size_allocate(self, allocation):
        if allocation.width != self._width:
            self._width = allocation.width
            if self._width >= _BOTH:
                self._temporary = None
            self._fit()
        # Update the child's orientation and minimum width before GtkBox
        # divides the space, including the first frame of a large resize.
        self._fit_content(allocation)
        Gtk.Box.do_size_allocate(self, allocation)

    def _toggle(self, button, which):
        if self._syncing:
            return
        if self.expanded:
            self.focus_activity(False)
            if which == "boards" and not self.sidebar.get_visible():
                button.set_active(True)
            return
        if self._width < _BOTH:
            self._temporary = which if button.get_active() else "chat"
        else:
            if which == "boards":
                self.config.board_list_visible = button.get_active()
            else:
                self.config.board_team_visible = button.get_active()
            self._save()
        self._fit()
        if not self.chat.get_visible() and button.get_active():
            panel = self.sidebar if which == "boards" else self.team
            GLib.idle_add(self._focus_in_panel, panel)

    def _focus_in_panel(self, panel):
        if panel.get_mapped() and not self.chat.get_visible():
            panel.child_focus(Gtk.DirectionType.TAB_FORWARD)
        return False

    def _return(self, toggle):
        if self.expanded:
            self.focus_activity(False)
            toggle.grab_focus()
            return
        self._temporary = "chat"
        self._fit()
        toggle.grab_focus()

    def _key(self, _widget, event):
        if event.keyval != Gdk.KEY_Escape or self.chat.get_visible():
            return False
        toggle = self.boards_button if self.sidebar.get_visible() else self.team_button
        self._return(toggle)
        return True

    def focus_activity(self, expanded):
        if expanded == self.expanded:
            return
        self.expanded = expanded
        if not expanded and self._temporary == "team" and self._width < _CHAT_MIN + _GUTTER + BOARD_TEAM_MIN:
            self._temporary = "chat"
        self._fit()
        self._on_focus_activity(expanded)

    def show_chat(self):
        self.focus_activity(False)
        if not self.chat.get_visible():
            self._temporary = None
            self._fit()

    def reset(self):
        self.focus_activity(False)
        self._temporary = None
        defaults = AppConfig()
        self.config.board_list_width = defaults.board_list_width
        self.config.board_team_width = defaults.board_team_width
        self.config.board_team_visible = self.config.board_list_visible = True
        self._save()
        self._fit()

    def _fit(self):
        left = self.config.board_list_visible
        right = self.config.board_team_visible
        if self._temporary:
            left, right = self._temporary == "boards", self._temporary == "team"
        elif self._width < _BOTH:
            if left:
                right = False
            if self._width < _CHAT_MIN + _GUTTER + (BOARD_LIST_MIN if left else BOARD_TEAM_MIN):
                left = right = False

        budget = self._width - _CHAT_MIN - _GUTTER * (left + right)
        minimum = left * BOARD_LIST_MIN + right * BOARD_TEAM_MIN
        chat = not (left or right) or budget >= minimum
        if self.expanded:
            left, right, chat = False, True, False
        self._left = self.config.board_list_width if left else 0
        self._right = self.config.board_team_width if right else 0
        if chat and (left or right) and self._left + self._right > budget:
            # Distribute spare space in proportion to preferred widths above each minimum.
            spare = budget - minimum
            total = self._left + self._right - minimum
            if left:
                self._left = BOARD_LIST_MIN + round(spare * (self._left - BOARD_LIST_MIN) / total)
            self._right = budget - self._left
        self._syncing = True
        for panel, handle, toggle, visible in (
            (self.sidebar, self.left_handle, self.boards_button, left),
            (self.team, self.right_handle, self.team_button, right),
        ):
            panel.set_visible(visible)
            panel.set_hexpand(not chat)
            handle.set_visible(visible and chat)
            toggle.set_active(visible)
        self._syncing = False
        self.chat.set_visible(chat)
        for back in self._back_buttons:
            back.set_visible(not chat)
        self._apply_widths()

    def _apply_widths(self):
        split = self.chat.get_visible()
        self.sidebar.set_size_request(self._left if split and self._left else -1, -1)
        self.team.set_size_request(self._right if split and self._right else -1, -1)

    def _resize(self, left, target, *, save=True):
        # The opposite divider must stay still, even if the window has been constrained.
        current, other = (self._left, self._right) if left else (self._right, self._left)
        limit = self._width - _CHAT_MIN - _GUTTER - (other + _GUTTER if other else 0)
        low = BOARD_LIST_MIN if left else BOARD_TEAM_MIN
        width = max(low, min(target, limit, BOARD_PANEL_MAX))
        if width == current:
            return
        if left:
            self._left = width
        else:
            self._right = width
        self._apply_widths()
        if save:
            self._commit_width(left)

    def _commit_width(self, left):
        # Persist once on release. A cancelled drag never changes the saved layout.
        if left:
            self.config.board_list_width = self._left
        else:
            self.config.board_team_width = self._right
        self._save()
