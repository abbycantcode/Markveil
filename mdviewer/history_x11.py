"""XFixes clipboard notifications with a bounded ICCCM selection requestor.

This connection never owns the clipboard. Each conversion has its own window so
timeouts, pause and clear can abandon an INCR stream without accepting late data.
"""

from __future__ import annotations

import ctypes as c
from dataclasses import dataclass, field
from typing import Callable

from gi.repository import GLib

_TEXT_TARGETS = (
    "UTF8_STRING", "text/plain;charset=utf-8", "text/plain;charset=UTF-8", "text/plain", "STRING",
)
_EXCLUDED_TARGETS = (
    "x-kde-passwordManagerHint",
    "application/x-kde-passwordManagerHint",
    "application/x-keepassxc",
    "org.nspasteboard.ConcealedType",
    "application/x-clipboard-confidential",
)
_MAX_TARGETS = 256
_TIMEOUT_MS = 1200
_PROPERTY_NOTIFY = 28
_SELECTION_NOTIFY = 31
_PROPERTY_CHANGE_MASK = 1 << 22
_SELECTION_OWNER_EVENTS = 0b111

XID = c.c_ulong
Display = c.c_void_p
_HEADER = [
    ("type", c.c_int),
    ("serial", c.c_ulong),
    ("send_event", c.c_int),
    ("display", Display),
]


class _FixesEvent(c.Structure):
    _fields_ = _HEADER + [
        ("window", XID), ("subtype", c.c_int), ("owner", XID), ("selection", XID),
        ("timestamp", XID), ("selection_timestamp", XID),
    ]


class _SelectionEvent(c.Structure):
    _fields_ = _HEADER + [
        ("requestor", XID), ("selection", XID), ("target", XID), ("property", XID),
        ("time", XID),
    ]


class _PropertyEvent(c.Structure):
    _fields_ = _HEADER + [
        ("window", XID), ("atom", XID), ("time", XID), ("state", c.c_int),
    ]


class _Event(c.Union):
    _fields_ = [
        ("type", c.c_int), ("fixes", _FixesEvent), ("selection", _SelectionEvent),
        ("property", _PropertyEvent), ("pad", c.c_long * 24),
    ]


def _bind(library, name, result, *parameters) -> None:
    function = getattr(library, name)
    function.restype = result
    function.argtypes = parameters


def _libraries():
    x = c.CDLL("libX11.so.6")
    fixes = c.CDLL("libXfixes.so.3")
    _bind(x, "XOpenDisplay", Display, c.c_char_p)
    _bind(x, "XCloseDisplay", c.c_int, Display)
    _bind(x, "XConnectionNumber", c.c_int, Display)
    _bind(x, "XDefaultRootWindow", XID, Display)
    _bind(x, "XCreateSimpleWindow", XID, Display, XID, c.c_int, c.c_int, c.c_uint,
          c.c_uint, c.c_uint, XID, XID)
    _bind(x, "XDestroyWindow", c.c_int, Display, XID)
    _bind(x, "XSelectInput", c.c_int, Display, XID, c.c_long)
    _bind(x, "XFlush", c.c_int, Display)
    _bind(x, "XSync", c.c_int, Display, c.c_int)
    _bind(x, "XPending", c.c_int, Display)
    _bind(x, "XNextEvent", c.c_int, Display, c.POINTER(_Event))
    _bind(x, "XInternAtom", XID, Display, c.c_char_p, c.c_int)
    _bind(x, "XGetSelectionOwner", XID, Display, XID)
    _bind(x, "XConvertSelection", c.c_int, Display, XID, XID, XID, XID, XID)
    _bind(x, "XDeleteProperty", c.c_int, Display, XID, XID)
    _bind(x, "XGetWindowProperty", c.c_int, Display, XID, XID, c.c_long, c.c_long,
          c.c_int, XID, c.POINTER(XID), c.POINTER(c.c_int), c.POINTER(c.c_ulong),
          c.POINTER(c.c_ulong), c.POINTER(c.c_void_p))
    _bind(x, "XFree", c.c_int, c.c_void_p)
    _bind(fixes, "XFixesQueryExtension", c.c_int, Display, c.POINTER(c.c_int), c.POINTER(c.c_int))
    _bind(fixes, "XFixesQueryVersion", c.c_int, Display, c.POINTER(c.c_int), c.POINTER(c.c_int))
    _bind(fixes, "XFixesSelectSelectionInput", None, Display, XID, XID, c.c_ulong)
    return x, fixes


def choose_target(offers: set[str]) -> str | None:
    if offers.intersection(_EXCLUDED_TARGETS):
        return None
    return next((name for name in _TEXT_TARGETS if name in offers), None)


def decode_text(data: bytes | bytearray, target: str, limit: int) -> str | None:
    try:
        text = data.decode("latin-1" if target == "STRING" else "utf-8")
    except UnicodeDecodeError:
        return None
    if "\0" in text or not text.strip() or len(text.encode("utf-8")) > limit:
        return None
    return text


@dataclass
class Transfer:
    window: int
    owner: int
    timestamp: int
    limit: int
    explicit: bool
    target: str = "TARGETS"
    incremental: bool = False
    timeout: int = 0
    data: bytearray = field(default_factory=bytearray)

    def append(self, chunk: bytes) -> bool:
        if len(self.data) + len(chunk) > self.limit:
            return False
        self.data.extend(chunk)
        return True


class X11Capture:
    def __init__(
        self, on_text: Callable[[str, bool], None], on_status: Callable[[str], None],
        item_limit: Callable[[], int], on_owner_change: Callable[[], None],
    ) -> None:
        self.x, self.fixes = _libraries()
        self.display = self.x.XOpenDisplay(None)
        if not self.display:
            raise OSError("X11 clipboard connection unavailable.")
        base, error = c.c_int(), c.c_int()
        major, minor = c.c_int(), c.c_int()
        if not (
            self.fixes.XFixesQueryExtension(self.display, c.byref(base), c.byref(error))
            and self.fixes.XFixesQueryVersion(self.display, c.byref(major), c.byref(minor))
            and major.value >= 2
        ):
            self.x.XCloseDisplay(self.display)
            raise OSError("X11 clipboard ownership notifications are unavailable.")
        self._fixes_event = base.value
        self.root = self.x.XDefaultRootWindow(self.display)
        self.watch_window = self._window()
        names = ("CLIPBOARD", "TARGETS", "ATOM", "INCR", "_MARKVEIL_CLIPBOARD", *_TEXT_TARGETS,
                 *_EXCLUDED_TARGETS)
        self.atoms = {
            name: self.x.XInternAtom(self.display, name.encode("ascii"), False)
            for name in names
        }
        self.clipboard = self.atoms["CLIPBOARD"]
        self.property = self.atoms["_MARKVEIL_CLIPBOARD"]
        self.item_limit = item_limit
        self.on_text = on_text
        self.on_status = on_status
        self.on_owner_change = on_owner_change
        self.observing = False
        self.own_window = 0
        self._transfer: Transfer | None = None
        self._ready: tuple[int, str, bool] | None = None
        self._queued_drain = 0
        self._source = GLib.unix_fd_add_full(
            GLib.PRIORITY_DEFAULT, self.x.XConnectionNumber(self.display),
            GLib.IOCondition.IN | GLib.IOCondition.HUP | GLib.IOCondition.ERR,
            self._on_fd,
        )

    def _window(self) -> int:
        return self.x.XCreateSimpleWindow(self.display, self.root, 0, 0, 1, 1, 0, 0, 0)

    def owner(self) -> int:
        return self.x.XGetSelectionOwner(self.display, self.clipboard)

    def observe(self, enabled: bool) -> None:
        if enabled == self.observing:
            return
        self.discard_pending()
        self.observing = enabled
        mask = _SELECTION_OWNER_EVENTS if enabled else 0
        self.fixes.XFixesSelectSelectionInput(self.display, self.watch_window, self.clipboard, mask)
        self.x.XFlush(self.display)

    def discard_pending(self) -> None:
        self.cancel()
        # Drop notifications already queued before a pause, resume, clear or limit change.
        self.x.XSync(self.display, True)

    def cancel(self) -> None:
        self._ready = None
        transfer, self._transfer = self._transfer, None
        if transfer is None:
            return
        if transfer.timeout:
            GLib.source_remove(transfer.timeout)
        self.x.XDestroyWindow(self.display, transfer.window)
        self.x.XFlush(self.display)

    def close(self) -> None:
        self.cancel()
        if self._queued_drain:
            GLib.source_remove(self._queued_drain)
            self._queued_drain = 0
        if self._source:
            GLib.source_remove(self._source)
        self.x.XCloseDisplay(self.display)

    def capture_current(self) -> None:
        self.discard_pending()
        owner = self.owner()
        if owner:
            self._begin(owner, 0, True)
        else:
            self.on_status("The clipboard is empty or unavailable.")

    def _begin(self, owner: int, timestamp: int, explicit: bool = False) -> None:
        transfer = Transfer(self._window(), owner, timestamp, self.item_limit(), explicit)
        self._transfer = transfer
        self.x.XSelectInput(self.display, transfer.window, _PROPERTY_CHANGE_MASK)
        transfer.timeout = GLib.timeout_add(_TIMEOUT_MS, self._timed_out, transfer)
        self._request(transfer)

    def _request(self, transfer: Transfer) -> None:
        self.x.XConvertSelection(
            self.display, self.clipboard, self.atoms[transfer.target], self.property,
            transfer.window, transfer.timestamp,
        )
        self.x.XFlush(self.display)

    def _timed_out(self, transfer: Transfer) -> bool:
        transfer.timeout = 0
        self._skip("The last clipboard offer timed out.")
        return GLib.SOURCE_REMOVE

    def _skip(self, status: str) -> None:
        self.cancel()
        self.on_status(status)

    def _on_fd(self, _fd, condition, *_args) -> bool:
        if condition & (GLib.IOCondition.HUP | GLib.IOCondition.ERR):
            # The graphical session has disconnected. Its clipboard is gone.
            self._source = 0
            self.on_status("The X11 clipboard connection closed.")
            return GLib.SOURCE_REMOVE
        if not self._queued_drain:
            self._drain()
        return GLib.SOURCE_CONTINUE

    def _drain(self) -> bool:
        self._queued_drain = 0
        for _ in range(128):
            if not self.x.XPending(self.display):
                if self._ready:
                    owner, text, explicit = self._ready
                    if self.owner() != owner:
                        self._ready = None
                    elif self.x.XPending(self.display):
                        continue
                    else:
                        self._ready = None
                        self.on_text(text, explicit)
                return GLib.SOURCE_REMOVE
            event = _Event()
            self.x.XNextEvent(self.display, c.byref(event))
            if event.type == self._fixes_event:
                self._on_owner(event.fixes)
            elif event.type == _SELECTION_NOTIFY:
                self._on_selection(event.selection)
            elif event.type == _PROPERTY_NOTIFY:
                self._on_property(event.property)
        self._queued_drain = GLib.idle_add(self._drain, priority=GLib.PRIORITY_DEFAULT)
        return GLib.SOURCE_REMOVE

    def _on_owner(self, event: _FixesEvent) -> None:
        self.cancel()
        if event.owner != self.own_window or not event.owner:
            self.on_owner_change()
        if (self.observing and event.subtype == 0 and event.owner
                and event.owner != self.own_window and event.owner == self.owner()):
            self._begin(event.owner, event.timestamp)

    def _read_property(self, transfer: Transfer, units: int):
        kind, fmt, count, extra = XID(), c.c_int(), c.c_ulong(), c.c_ulong()
        value = c.c_void_p()
        try:
            result = self.x.XGetWindowProperty(
                self.display, transfer.window, self.property, 0, units,
                False, 0, c.byref(kind), c.byref(fmt), c.byref(count),
                c.byref(extra), c.byref(value),
            )
            if result or not kind.value:
                return 0, 0, 0, None
            if extra.value:
                return kind.value, fmt.value, extra.value, None
            if fmt.value == 32:
                payload = tuple(c.cast(value, c.POINTER(XID))[:count.value])
            elif fmt.value == 8:
                payload = c.string_at(value, count.value)
            else:
                payload = None
            return kind.value, fmt.value, 0, payload
        finally:
            if value:
                self.x.XFree(value)

    def _on_selection(self, event: _SelectionEvent) -> None:
        transfer = self._transfer
        if (transfer is None or event.requestor != transfer.window or event.selection != self.clipboard
                or event.target != self.atoms[transfer.target] or transfer.incremental):
            return
        if event.property != self.property or self.owner() != transfer.owner:
            self._skip("The last clipboard offer could not be read.")
            return
        if transfer.target == "TARGETS":
            self._on_targets(transfer)
        else:
            self._on_data(transfer)

    def _on_targets(self, transfer: Transfer) -> None:
        kind, fmt, extra, values = self._read_property(transfer, _MAX_TARGETS)
        if kind != self.atoms["ATOM"] or fmt != 32 or extra or not values:
            self._skip("The last clipboard offer did not provide a usable format list.")
            return
        offered = set(values)
        target = choose_target({
            name for name in (*_TEXT_TARGETS, *_EXCLUDED_TARGETS) if self.atoms[name] in offered
        })
        if target is None:
            self._skip("The last clipboard offer was excluded or had no plain text.")
            return
        self.x.XDeleteProperty(self.display, transfer.window, self.property)
        transfer.target = target
        self._request(transfer)

    def _on_property(self, event: _PropertyEvent) -> None:
        transfer = self._transfer
        if (transfer and transfer.incremental and event.state == 0
                and event.window == transfer.window and event.atom == self.property):
            if self.owner() == transfer.owner:
                self._on_data(transfer)
            else:
                self.cancel()

    def _on_data(self, transfer: Transfer) -> None:
        remaining = transfer.limit - len(transfer.data)
        units = max(1, (remaining + 3) // 4)
        kind, fmt, extra, data = self._read_property(transfer, units)
        too_large = f"The last clipboard item exceeded {transfer.limit // 1024} KiB."
        if extra:
            self._skip(too_large)
            return
        if kind == self.atoms["INCR"] and not transfer.incremental and fmt == 32 and len(data) == 1:
            if data[0] > transfer.limit:
                self._skip(too_large)
                return
            transfer.incremental = True
        elif fmt == 8 and kind == self.atoms[transfer.target]:
            if not transfer.append(data):
                self._skip(too_large)
                return
            if not transfer.incremental or not data:
                text = decode_text(transfer.data, transfer.target, transfer.limit)
                # A zero-length INCR chunk also needs an acknowledgement.
                self.x.XDeleteProperty(self.display, transfer.window, self.property)
                self.cancel()
                if text is not None:
                    self._ready = (transfer.owner, text, transfer.explicit)
                else:
                    self.on_status("The last clipboard item was empty or invalid plain text.")
                return
        else:
            self._skip("The last clipboard item used an unsupported text encoding.")
            return
        self.x.XDeleteProperty(self.display, transfer.window, self.property)
        self.x.XFlush(self.display)
