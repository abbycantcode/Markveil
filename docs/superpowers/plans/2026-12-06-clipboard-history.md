# Markveil Clipboard History Implementation Plan

The first PR delivers session recall from sections 1–6 and 8 of the clipboard history spec. Section 7 and acceptance case A09 define the subsequent snapshot release. The first PR is ready to integrate after automated verification and review. Claim desktop support only after running the platform acceptance matrix.

## 1. Establish the X11 test environment

- [x] Use a nested Xephyr X11 server and a private D-Bus session with isolated XDG directories. Copy synthetic material with X11 clients only.
- [x] Prove CLIPBOARD ownership notification, TARGETS negotiation, bounded reading, and restore after picker dismissal. Check PRIMARY isolation and same-owner changes. Use GNOME Wayland only to check the manual path.
- [x] Measure the command startup baseline and the monitor's idle CPU, resident memory and search time. Working targets on the test machine are no polling, under 0.5% of one core at idle, under 100 MiB RSS at default capacity, under 150 ms for a warmed search, and no history imports or subprocesses on ordinary editor launch.

## 2. Implement retention and configuration

- [x] Add `mdviewer/history.py` and `tests/test_history.py`. Build the memory-only store with verbatim text, exact deduplication, newest-first order, safe compact previews, literal casefolded search, and count, per-item, and aggregate quotas. Reject invalid settings atomically and trim existing entries when limits decrease.
- [x] Store only the enabled preference and numeric limits under XDG config. Use atomic writes and register a separate XDG autostart command on opt-in.
- [x] Cover Unicode byte boundaries, oversized and malformed values, duplicate promotion, search beyond previews, removing, clearing and shrinking limits.

## 3. Implement bounded X11 capture and lifecycle

- [x] Add `mdviewer/history_x11.py` and `tests/test_history_x11.py`. Subscribe with XFixes to the regular CLIPBOARD. Handle TARGETS first, choose one supported plain-text target, and reject exclusion hints. Read direct and INCR transfers into a bounded buffer. Cap target lists, verify ownership, use a unique request window per transfer, and time out unresponsive owners.
- [x] Add `mdviewer/history_app.py` for a GTK-only process keyed to the seat, graphical display and session. Start observation only on opt-in or configured login. On pause, disable, lock and clear, cancel pending reads. Use the matching logind session when present and display when lock detection is unavailable. Do not observe XWayland as system-wide history.
- [ ] Check owner replacement, timeout, oversize recovery, own restore echoes and restart without replay. Verify GTK owns restored text after the picker closes.

## 4. Integrate the picker and Studio

- [x] Add a separate `--clipboard-history` launch path in `mdviewer/cli.py`, a desktop entry, installer and AUR entries. Leave existing shortcuts in place and show the command for a user-assigned shortcut.
- [x] Implement a GTK picker with focused search, keyboard and pointer recall, status, pause, clear confirmation, remove, limits, explicit capture and retry, and Open in Markveil. Use an owning GTK process to keep restored text available.
- [x] Connect Studio and the launcher to the picker. Preserve manual history, route active capture through one session list and provide explicit Keep as Markdown. Pass transient draft text through stdin and omit unsaved clipboard tabs from hot exit. Add regression tests for the existing CLI and Studio workflows.

## 5. Add the desktop shortcut and current clipboard view

- [x] Keep the lightweight history process independent of Studio and start it at login after opt-in. Expose the current captured text above the scrollable list in the compact GTK picker.
- [x] Register Super+V on GNOME when available. Detect existing bindings and support reassigning the GNOME Notifications chord after confirmation when another notification shortcut is configured. Keep the standalone picker command usable on other desktops.

## 6. Verify, review and integrate

- [x] Run the full GTK3/WebKit2 suite and CI lint/syntax checks. Record test environment, capability-specific results, benchmark observations, and gaps against A01–A08 and A10.
- [ ] Review the diff, push the branch, open a draft PR, and check the published commit and CI. Mark it ready and merge that verified commit. Fetch and fast-forward the original checkout to the merged remote main.

## Snapshot follow-up

Ship this independently after session recall. Add a local store with explicit selection and naming, immutable ordered entries, owner-only filesystem permissions, atomic writes, bounded metadata and per-snapshot and total quotas. Add an independent snapshot list and view. Restore a selected item explicitly, applying current live admission limits only to live history. Verify reboot survival, permissions, interrupted and failed writes, corrupt files and version errors, quota behavior and confirmed deletion as specified in A09.
