# Clipboard History desktop verification

## Shared pause

<!-- markveil:picker -->
The [v2.5.0 picker screenshot](screenshots/clipboard-history.png) shows a note, list, table, Markdown, code and link with **All capture paused**. The button beside search filters clips by type. In the picker menu, **Resume all capture** restores the previous history and project settings.

The GTK picker test in `tests/test_history_picker_projects.py` checks the pause notice and the disabled recording controls. The service tests in `tests/test_clipboard_projects.py` cover pending copies, resuming with history disabled or paused, and closing a project while paused. These checks use an isolated session and simulated clipboard events.

## GNOME Wayland unlock regression

In a disposable GNOME 46 session, copy a sample line and open the picker. Lock the session, unlock it, then copy a second line. Press `Super+V` and verify that both lines appear and that restoring the first line works. Repeat with **Pause all capture** selected and verify that capture stays paused after unlock.

The headless GNOME 46 check simulated both the session mode and the screen shield. Leave `unlock-dialog` while the shield is still locked, then emit the shield's `locked-changed` signal after clearing its lock. Repeat with the two unlock events reversed. In both orders the picker stayed closed and capture stayed suspended until both states cleared. Copies made while locked were skipped. Changing session mode alone misses the delayed unlock case.

## Collecting earlier clips

Use five sample clips and a separate clipboard project. Pause recording, choose **Select clips** in the picker menu, filter the list and select all five across different searches. Check that **Review** shows the oldest first. Move one with `Alt+↑`, choose **Bullets** and compare the preview with the text delivered to the paused project. A single Undo should remove the batch. Recording should remain paused.

Repeat with **New note** and **Append to note**. Check that a changed destination requires another selection. Outside selection mode, pressing `Enter` should still copy one entry. The automated tests use synthetic data in a private display and session bus.

## Desktop test history

The initial build is the native GTK3 checkout on Ubuntu 24.04.5, tested on an AMD Ryzen 5 5600U. The X11 checks used Xephyr 21.1.12 with XFixes 6.0.0, GTK 3.24.41 and a private D-Bus session. Clipboard fixtures used GTK selection owners and the Markveil picker. The GNOME shortcut probe used GNOME Shell 46.0 and GNOME Settings Daemon in a separate nested X11 display. The Wayland probe used an isolated GNOME Shell 46.0 / Mutter 46.2 compositor on the same Ubuntu workstation, with the Markveil extension enabled.

| Test environment | Background observation | One-shot read | Clipboard write | Global shortcut | Lock detection |
| --- | --- | --- | --- | --- | --- |
| Xephyr X11 from the source checkout | Pass for native X11 ownership changes, exclusion hints and incremental transfer | Pass for regular plain text | Pass after picker dismissal and verified failure handling | Manual command; desktop binding untested | Untested |
| Nested GNOME X11 from the source checkout | Pass for headless service start | See Xephyr tests | See Xephyr tests | Super+V dispatched to the picker after reassigning from Notifications in isolated settings | Untested |
| Headless GNOME Wayland with the Markveil extension | Pass for native GTK Ctrl+C while Studio and the picker were closed, eight-copy recall, format exclusion, overflow recovery and pause | Compositor reads verified; ordinary focused GTK fallback is separate | Pressing Enter on a selected row copied the older item byte for byte. Ctrl+V pasted it into a separate native GTK app. | Super+V opened the already populated picker through GNOME Settings Daemon | Shell lock mode stopped capture and unlock skipped the locked interval |
| Other Wayland compositors and XWayland inside Wayland | Manual mode | Untested | Untested | Desktop-defined binding | Untested |
| Native GNOME, Plasma or Xfce Xorg logins, packaged builds, remote desktops and multiple seats | Untested | Untested | Untested | Untested | Untested |

| Acceptance case | Evidence |
| --- | --- |
| A01 · Eight-copy recall | Eight synthetic X11 copies with the picker dismissed, followed by CLI launch, search beyond the preview, byte-for-byte restore and reread after dismissal. GNOME shortcut setup and actual picker dispatch were verified separately in nested X11. The isolated GNOME Wayland run also captured a physical-equivalent Ctrl+C from a separate native GTK process and opened the populated picker through Super+V. Full terminal/browser/editor acceptance remains untested. |
| A02 · Order and capacity | Automated duplicate promotion, oldest-first eviction, and immediate limit trimming. |
| A03 · Size and fidelity | Automated tests at 65,535–65,537 UTF-8 bytes, including multibyte characters, and recall with indentation, CR/LF, combining characters and final newline. Oversized X11 clipboard text remained available to its original owner. |
| A04 · Mixed formats | Strict plain-text target negotiation and a real hinted X11 offer whose content was never requested. Existing Studio HTML-conversion tests pass. Real source-app coverage for rich and file-only offers remains untested. |
| A05 · Resources | Verified 16 MiB aggregate eviction, a 1 MiB GTK INCR transfer and rejection of a larger transfer. The default-capacity picker measured 69 MiB RSS, 0.05% of a core in an idle GTK loop, and 7.4 ms median search and GTK model refresh, including 100 entries of 64 KiB. Search has a separate 75 ms input debounce. The picker process did not load WebKit. The challenger exercised an unknown-length INCR stream and verified overflow cancellation, selection ownership preservation and recovery on the next copy. |
| A06 · Session controls | Enable starts empty. Verified capture with the picker closed, pause/resume, clear of an already queued copy, and disable removing the login entry. Desktop lock, logout and reboot remain untested. |
| A07 · Races and coexistence | Two CLI launches open the same picker. A successful restore promotes the entry once. The stale-row regression test covers a selection changed just before its view refresh. An unresponsive owner timed out, and pause and clear cancelled a stalled incremental transfer. A second clipboard manager and XWayland bridge behavior remain untested. |
| A08 · Accessibility and degraded use | Search focus, keyboard activation, GTK accessible names, and refused writes preserving the selection are covered. A single click selects the row without writing. Preview is available in the picker menu or by pressing Space on a list row. Settings tests cover custom-shortcut conflicts and preserving the other Notifications shortcut. Screen-reader operation remains untested. |
| A09 · Snapshots | Planned for the separate snapshot release. |
| A10 · Existing workflows and privacy | Existing Studio and shortcut smoke tests pass. The transient draft test checks that a synthetic clipboard marker is absent from the hot-exit database. A clipboard draft opens without rendering its hidden preview and blocks remote images when Preview is explicitly opened. |

On this host, the pre-existing Markdown renderer benchmark also fails on unchanged main, taking 106 ms against the 90 ms prose budget. It measures a separate renderer path.

On the Ubuntu workstation’s live GNOME Wayland session the Wayland registry exposed `wl_data_device_manager` and no background data-control protocol. The optional extension is the capture path on GNOME 46. GNOME discovers a newly installed local extension at the next sign-in.

For v2.1.0, a clean source install in a private profile registered a valid clipboard launcher and login entry. A fresh isolated GNOME 46 Wayland shell loaded the installed extension. Launching the generated login entry started the service with Studio closed. Super+V opened the populated picker, and Enter restored the older clip for Ctrl+V into a separate native GTK app.

The Arch package built and installed in a clean Arch Linux container. Its installed picker started in a private X11 session. The package includes the GNOME Shell extension and the clipboard launcher.

### Project recording controls

On GNOME Shell 46 with Dash to Panel 74, open a project while another app has focus and the Activities overview is closed. Each enabled monitor should show one project stack beside its panel indicators. With one project, click the stack to pause or resume. With multiple projects, open the stack, select a project by name and choose its recording action. Opening the project note is a separate menu action.

A private two-monitor Wayland session reproduced the missing control with extension version 2. Version 3 showed the red control on both panels with synthetic project state and handled mouse clicks from either monitor. Moving the panel, hiding its right indicator box, changing monitor count, and disabling or re-enabling Dash to Panel preserved one set of controls per visible panel. The Ubuntu Dock and stock Activities dash checks also passed.

For the v2.1.1 candidate, a native GTK app supplied clipboard text to two projects in a private GNOME 46 Wayland installation. Clicking either monitor’s recording control paused or resumed capture while the source app kept keyboard focus. The saved Markdown files matched the expected bytes, including duplicate and multiline entries. Project-only recording preserved ordinary history, and enabling mirroring added the next clip to both destinations. Recording continued after Save As. Closing a project removed its controls and left the note open for further edits.
