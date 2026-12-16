import Atk from 'gi://Atk';
import Clutter from 'gi://Clutter';
import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import GObject from 'gi://GObject';
import St from 'gi://St';

import * as BoxPointer from 'resource:///org/gnome/shell/ui/boxpointer.js';
import * as Dash from 'resource:///org/gnome/shell/ui/dash.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import * as PopupMenu from 'resource:///org/gnome/shell/ui/popupMenu.js';

const INTERFACE = 'dev.abby.markveil.ClipboardHistory';
const STUDIO_ID = 'dev.abby.markveil';
const UBUNTU_DOCK = 'dashtodockContainer';
const DASH_TO_PANEL = 'dash-to-panel@jderose9.github.com';

export function projectPickerName() {
    const wayland = GLib.getenv('WAYLAND_DISPLAY');
    const runtime = GLib.getenv('XDG_RUNTIME_DIR') ?? '';
    const seat = GLib.getenv('XDG_SEAT') || 'seat0';
    let display = GLib.getenv('DISPLAY') ?? '';
    if (wayland) {
        display = GLib.path_is_absolute(wayland) ? wayland : GLib.build_filenamev([runtime, wayland]);
    } else {
        const colon = display.lastIndexOf(':');
        const dot = colon >= 0 ? display.indexOf('.', colon) : -1;
        if (dot >= 0)
            display = display.slice(0, dot);
    }
    const identity = new GLib.Bytes(new TextEncoder().encode(`${seat}\0${display}`));
    const digest = GLib.compute_checksum_for_bytes(GLib.ChecksumType.SHA256, identity);
    return `dev.abby.markveil.History.s${digest.slice(0, 24)}`;
}

const recordingAction = recording => recording ? 'Stop recording' : 'Start recording';

function projectInitial(title) {
    const name = title.normalize('NFC').toUpperCase();
    return name.match(/[\p{L}\p{N}]\p{M}*/u)?.[0] ?? name.match(/\P{M}\p{M}*|\p{M}+/u)?.[0] ?? '?';
}

function createMark() {
    const actor = new St.BoxLayout({
        name: 'markveil-clipboard-project-mark',
        y_align: Clutter.ActorAlign.CENTER,
    });
    const label = new St.Label({
        name: 'markveil-clipboard-project-initial',
        x_expand: true,
        y_align: Clutter.ActorAlign.CENTER,
    });
    const status = new St.Icon({
        name: 'markveil-clipboard-project-status',
        y_align: Clutter.ActorAlign.CENTER,
    });
    actor.add_child(label);
    actor.add_child(status);
    return {actor, label, status};
}

function updateMark({actor, label, status}, project, fontSize, iconSize, inStack = false) {
    const color = project.recording ? '#c22137' : inStack ? 'transparent' : '#35363a';
    actor.style = `background-color: ${color}; color: white; border-radius: 4px;
        spacing: 1px; padding: 0 2px; font-weight: bold; font-size: ${fontSize}px;`;
    label.text = project.mark;
    status.icon_size = iconSize;
    status.icon_name = project.recording ? 'media-playback-stop-symbolic' : 'media-playback-start-symbolic';
}

const ProjectStack = GObject.registerClass(
class ProjectStack extends Dash.DashItemContainer {
    _init(dash, side, action) {
        super._init();
        this.name = 'markveil-clipboard-projects';
        this._side = side;
        this._dash = dash;
        this._action = action;
        this._projects = [];
        this._marks = [];
        this._menuRows = [];
        this._hoverTimeout = 0;
        this._markLayout = new Clutter.GridLayout({
            column_spacing: 1,
            row_spacing: 1,
            column_homogeneous: true,
        });
        this._markBox = new St.Widget({
            layout_manager: this._markLayout,
            x_align: Clutter.ActorAlign.CENTER,
            y_align: Clutter.ActorAlign.CENTER,
        });
        const button = new St.Button({
            name: 'markveil-clipboard-project-stack',
            style_class: dash ? 'app-well-app' : 'panel-button',
            child: this._markBox,
            can_focus: true,
            track_hover: true,
        });
        button.add_accessible_state(Atk.StateType.HAS_POPUP);
        this.setChild(button);

        button.connect('clicked', () => {
            this._hideTooltip();
            if (this._projects.length === 1 && !this._allPaused)
                this._action(this._projects[0].id, 'toggle');
            else
                this._openMenu();
        });
        button.connect('notify::hover', () => {
            this._hideTooltip();
            if (button.hover && !this._menu?.isOpen) {
                this._hoverTimeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 400, () => {
                    this._hoverTimeout = 0;
                    this.showLabel();
                    return GLib.SOURCE_REMOVE;
                });
            }
        });
        button.connect('button-press-event', (_, event) =>
            event.get_button() === 3 ? this._openMenu() : Clutter.EVENT_PROPAGATE);
        button.connect('key-press-event', (_, event) => {
            const key = event.get_key_symbol();
            const shiftF10 = key === Clutter.KEY_F10 && (event.get_state() & Clutter.ModifierType.SHIFT_MASK);
            return key === Clutter.KEY_Menu || shiftF10 ? this._openMenu() : Clutter.EVENT_PROPAGATE;
        });
        Main.overview.connectObject('hiding', () => {
            this._hideTooltip();
            this._menu?.close();
        }, this);
        this.connect('destroy', () => {
            this._cancelTooltip();
            this._menu?.destroy();
        });
        this.setIconSize(dash?.iconSize ?? 24);
    }

    update(projects, allPaused) {
        const changed = allPaused !== this._allPaused || projects.length !== this._projects.length ||
            projects.some(({id, title, mark}, index) => {
                const previous = this._projects[index];
                return id !== previous.id || title !== previous.title || mark !== previous.mark;
            });
        this._projects = projects;
        this._allPaused = allPaused;
        const [first] = projects;
        const active = projects.find(project => project.recording);
        const activeName = active && (projects.some(project => project !== active && project.title === active.title)
            ? `${active.title} (${active.mark})` : active.title);
        this.setLabelText(allPaused ? 'All capture paused' :
            projects.length === 1 ? `${first.title} · ${recordingAction(first.recording)}` :
            `Clipboard projects · ${active ? `Recording ${activeName}` : 'Paused'}`);
        if (this.label.visible)
            this.showLabel();

        if (changed) {
            this._createMarks();
            this._menu?.close();
            this._menu?.removeAll();
            this._menuRows = [];
        }
        this._updateMarks();
        this._updateMenu();
    }

    setIconSize(size) {
        size = Math.min(size, 48);
        if (size === this._iconSize)
            return;
        this._iconSize = size;
        if (this._projects.length && this._columns !== this._columnCount())
            this._createMarks();
        this._updateMarks();
    }

    _columnCount() {
        const vertical = this._side === St.Side.LEFT || this._side === St.Side.RIGHT;
        if (vertical)
            return 1;
        // One row leaves initials legible on panels too shallow for two lines of text.
        if (this._iconSize < 36)
            return this._projects.length;
        return this._projects.length <= 2 ? 1 : 2;
    }

    _createMarks() {
        this._markBox.destroy_all_children();
        this._columns = this._columnCount();
        this._markBox.style = this._projects.length > 1
            ? 'padding: 1px; border: 1px solid #56585b; border-radius: 6px; background-color: #35363a;'
            : 'padding: 0;';
        this._marks = this._projects.map((_, index) => {
            const mark = createMark();
            this._markLayout.attach(mark.actor, index % this._columns, Math.floor(index / this._columns), 1, 1);
            return mark;
        });
    }

    _updateMarks() {
        const single = this._projects.length === 1;
        const fontSize = Math.max(10, Math.min(single ? 17 : 13, Math.round(this._iconSize * 0.36)));
        const iconSize = Math.max(8, fontSize - (single ? 0 : 2));
        this._marks.forEach((mark, index) => updateMark(mark, this._projects[index], fontSize, iconSize, !single));
    }

    _openMenu() {
        this._hideTooltip();
        if (!this._menu) {
            // The non-reactive wrapper anchors the menu without taking Enter and Space from the button.
            const menu = new PopupMenu.PopupMenu(this, 0.5, this._side);
            menu.actor.name = 'markveil-clipboard-project-menu';
            menu.actor.add_style_class_name('app-menu');
            const button = this.child;
            menu.connectObject('open-state-changed', (_, opened) => {
                if (opened)
                    button.add_accessible_state(Atk.StateType.EXPANDED);
                else
                    button.remove_accessible_state(Atk.StateType.EXPANDED);
            }, button);
            menu.connect('open-state-changed', (_, opened) => {
                if (this._dash?.get_stage())
                    this._dash._itemMenuStateChanged(this, opened);
            });
            Main.uiGroup.add_child(menu.actor);
            menu.actor.hide();
            const manager = new PopupMenu.PopupMenuManager(this.child);
            manager.addMenu(menu);
            this._menu = menu;
        }
        if (this._menu.isEmpty())
            this._populateMenu();
        this._menu.open(BoxPointer.PopupAnimation.FADE);
        this._menu.actor.navigate_focus(null, St.DirectionType.TAB_FORWARD, false);
        return Clutter.EVENT_STOP;
    }

    _populateMenu() {
        const single = this._projects.length === 1;
        if (this._allPaused !== null) {
            const action = this._allPaused ? 'resume-all' : 'pause-all';
            this._menu.addAction(this._allPaused ? 'Resume all capture' : 'Pause all capture',
                () => this._action(this._projects[0].id, action));
        }
        this._menuRows = this._projects.map(project => {
            const addAction = (menu, label, verb) => menu.addAction(label, event =>
                this._action(project.id, verb, event?.get_time() ?? 0));
            let menu = this._menu;
            let toggle, mark, row;
            if (!single) {
                row = new PopupMenu.PopupSubMenuMenuItem(project.title);
                mark = createMark();
                row.insert_child_below(mark.actor, row.label);
                this._menu.addMenuItem(row);
                menu = row.menu;
                toggle = addAction(menu, recordingAction(project.recording), 'toggle');
                toggle.setSensitive(!this._allPaused);
            }
            const open = addAction(menu, 'Open document', 'open');
            const close = addAction(menu, 'Close project', 'close');
            return {row, mark, toggle, open, close};
        });
        this._updateMenu();
    }

    _updateMenu() {
        this._menuRows.forEach(({row, mark, toggle, open, close}, index) => {
            const project = this._projects[index];
            const name = row ? `${project.title} (${project.mark})` : project.title;
            if (row) {
                updateMark(mark, project, 12, 10);
                row.accessible_name = `${name} · ${project.recording ? 'Recording' : 'Paused'}`;
                toggle.label.text = recordingAction(project.recording);
                toggle.accessible_name = `${toggle.label.text} · ${name}`;
            }
            open.accessible_name = `Open document · ${name}`;
            close.accessible_name = `Close project · ${name}`;
        });
    }

    showLabel() {
        if (!this.mapped)
            return;
        const monitor = Main.layoutManager.findMonitorForActor(this);
        if (!monitor)
            return;
        const text = [...this._labelText];
        this.label.text = text.length > 62 ? text.slice(0, 61).join('') + '…' : this._labelText;
        this.label.remove_all_transitions();
        this.label.opacity = 255;
        this.label.show();
        const [x, y] = this.get_transformed_position();
        const [width, height] = this.get_transformed_size();
        const [, , labelWidth, labelHeight] = this.label.get_preferred_size();
        const gap = 7;
        let left = x + (width - labelWidth) / 2;
        let top = y + (height - labelHeight) / 2;
        if (this._side === St.Side.LEFT)
            left = x + width + gap;
        else if (this._side === St.Side.RIGHT)
            left = x - labelWidth - gap;
        else if (this._side === St.Side.TOP)
            top = y + height + gap;
        else
            top = y - labelHeight - gap;
        this.label.set_position(
            Math.max(monitor.x, Math.min(left, monitor.x + monitor.width - labelWidth)),
            Math.max(monitor.y, Math.min(top, monitor.y + monitor.height - labelHeight)));
    }

    _cancelTooltip() {
        if (this._hoverTimeout) {
            GLib.source_remove(this._hoverTimeout);
            this._hoverTimeout = 0;
        }
    }

    _hideTooltip() {
        this._cancelTooltip();
        this.label.hide();
    }
});

export class ProjectDock {
    constructor(name) {
        this._path = '/' + name.replaceAll('.', '/') + '/Clipboard';
        this._bus = Gio.DBus.session;
        this._cancellable = new Gio.Cancellable();
        this._owner = null;
        this._projectSignals = [];
        this._refreshToken = 0;
        this._projects = [];
        this._projectMarks = new Map();
        this._pending = new Set();
        this._groups = new Map();
        this._panelManager = null;
        this._panelsCreated = 0;
        this._idle = 0;
        this._dockChanged = (_, actor) => {
            if (actor.name === UBUNTU_DOCK)
                this._queueReconcile();
        };
        const uiGroup = Main.layoutManager.uiGroup;
        this._added = uiGroup.connect('child-added', this._dockChanged);
        this._removed = uiGroup.connect('child-removed', this._dockChanged);
        this._extensionsChanged = Main.extensionManager.connect('extension-state-changed', (_manager, extension) => {
            if (extension.uuid === DASH_TO_PANEL)
                this._queueReconcile();
        });
        this._session = Main.sessionMode.connect('updated', () => this._queueReconcile());
        this._overview = Main.overview.connect('showing', () => this._queueReconcile());
        this._watch = Gio.bus_watch_name_on_connection(this._bus, name, Gio.BusNameWatcherFlags.NONE,
            (_bus, _name, owner) => this._setOwner(owner), () => this._setOwner(null));
    }

    destroy() {
        this._cancellable.cancel();
        Gio.bus_unwatch_name(this._watch);
        this._setOwner(null);
        const uiGroup = Main.layoutManager.uiGroup;
        uiGroup.disconnect(this._added);
        uiGroup.disconnect(this._removed);
        Main.extensionManager.disconnect(this._extensionsChanged);
        this._watchPanels(null);
        Main.sessionMode.disconnect(this._session);
        Main.overview.disconnect(this._overview);
        if (this._idle)
            GLib.source_remove(this._idle);
        this._idle = 0;
        for (const group of this._groups.values())
            group.destroy();
    }

    _locked() {
        return Main.sessionMode.isLocked || Main.sessionMode.isGreeter || Main.screenShield?.locked === true;
    }

    _setOwner(owner) {
        for (const id of this._projectSignals)
            this._bus.signal_unsubscribe(id);
        this._projectSignals = [];
        this._owner = owner;
        this._pending.clear();
        this._refreshToken++;
        this._projects = [];
        this._projectMarks.clear();
        this._queueReconcile();
        if (!owner)
            return;
        this._projectSignals = [
            this._bus.signal_subscribe(owner, INTERFACE, 'ProjectsChanged',
                this._path, null, Gio.DBusSignalFlags.NONE, () => this._refresh()),
            this._bus.signal_subscribe(owner, INTERFACE, 'ProjectPresented',
                this._path, null, Gio.DBusSignalFlags.NONE, (_bus, sender, _path, _interface, _signal, parameters) => {
                    if (sender === this._owner && !this._locked())
                        this._focusStudio(...parameters.deep_unpack());
                }),
        ];
        this._refresh();
    }

    _focusStudio(owner, timestamp) {
        // Each project has its own Studio instance, even when several titles match.
        const window = global.get_window_actors().map(actor => actor.meta_window).find(window =>
            window?.get_gtk_unique_bus_name() === owner && window.get_gtk_application_id() === STUDIO_ID);
        if (window)
            Main.activateWindow(window, timestamp);
    }

    _refresh(legacy = false) {
        if (!this._owner)
            return;
        const token = ++this._refreshToken;
        const method = legacy ? 'GetProjects' : 'GetProjectState';
        this._bus.call(this._owner, this._path, INTERFACE, method, null,
            new GLib.VariantType(legacy ? '(a(ssb))' : '(a(ssb)b)'),
            Gio.DBusCallFlags.NO_AUTO_START, 2000, this._cancellable,
            (bus, result) => {
                let projects = [];
                let allPaused = null;
                try {
                    [projects, allPaused = null] = bus.call_finish(result).deep_unpack();
                } catch (error) {
                    if (token === this._refreshToken && !legacy &&
                        error.matches(Gio.DBusError, Gio.DBusError.UNKNOWN_METHOD)) {
                        this._refresh(true);
                        return;
                    }
                }
                if (token === this._refreshToken) {
                    this._allPaused = allPaused;
                    this._projects = projects.slice(0, 4);
                    this._queueReconcile();
                }
            });
    }

    _act(id, action, timestamp = 0) {
        if (!this._owner || this._locked() || this._pending.has(id))
            return;
        const owner = this._owner;
        this._pending.add(id);
        const legacyParameters = new GLib.Variant('(ss)', [id, action]);
        const request = (method, parameters) => {
            this._bus.call(owner, this._path, INTERFACE, method, parameters,
                null, Gio.DBusCallFlags.NO_AUTO_START, 3000, this._cancellable, (bus, result) => {
                    try {
                        bus.call_finish(result);
                    } catch (error) {
                        if (method === 'OpenProject' && owner === this._owner && !this._locked() &&
                            error.matches(Gio.DBusError, Gio.DBusError.UNKNOWN_METHOD)) {
                            request('ProjectAction', legacyParameters);
                            return;
                        }
                    }
                    if (owner === this._owner) {
                        this._pending.delete(id);
                        this._refresh();
                    }
                });
        };
        if (action === 'open')
            request('OpenProject', new GLib.Variant('(su)', [id, timestamp]));
        else
            request('ProjectAction', legacyParameters);
    }

    _queueReconcile() {
        if (this._idle || this._cancellable.is_cancelled())
            return;
        this._idle = GLib.idle_add(GLib.PRIORITY_DEFAULT_IDLE, () => {
            this._idle = 0;
            this._reconcile();
            return GLib.SOURCE_REMOVE;
        });
    }

    _watchPanels(manager) {
        if (manager === this._panelManager)
            return;
        if (this._panelsCreated)
            this._panelManager.disconnect(this._panelsCreated);
        this._panelManager = manager;
        this._panelsCreated = manager ? manager.connect('panels-created', () => this._queueReconcile()) : 0;
    }

    _hosts() {
        this._watchPanels(global.dashToPanel ?? null);
        const panels = this._panelManager?.panels ?? [];
        if (panels.length) {
            return panels.map(panel => {
                const boxes = [panel._rightBox, panel._leftBox, panel._centerBox];
                const parent = boxes.find(box => box?.visible) ?? panel._rightBox;
                return {key: panel, side: panel.getPosition(), parent, boxes};
            });
        }
        const docks = Main.layoutManager.uiGroup.get_children().filter(actor => actor.name === UBUNTU_DOCK);
        const hosts = docks.length ? docks.map(dock => [dock.dash, dock.position]) : [[Main.overview.dash, St.Side.BOTTOM]];
        return hosts.map(([dash, side]) => ({key: dash, dash, side, parent: dash?._box?.get_parent()}));
    }

    _reconcile() {
        const hosts = this._hosts();
        const projects = this._locked() ? [] : this._projectsWithMarks();
        const targets = new Map(projects.length ? hosts.filter(host => host.parent).map(host => [host.key, host]) : []);
        for (const [key, group] of this._groups) {
            const target = targets.get(key);
            if (!target || target.parent !== group.get_parent() || target.side !== group._side)
                group.destroy();
        }
        for (const host of targets.values()) {
            const group = this._groups.get(host.key) ?? this._addGroup(host);
            group.update(projects, this._allPaused);
        }
    }

    _projectsWithMarks() {
        // While locked, the picker publishes an empty list. Keep living IDs recognizable on unlock.
        if (!this._projects.length)
            return [];
        const ids = new Set(this._projects.map(([id]) => id));
        for (const id of this._projectMarks.keys()) {
            if (!ids.has(id))
                this._projectMarks.delete(id);
        }
        const used = new Set(this._projectMarks.values());
        return this._projects.map(([id, title, recording]) => {
            let mark = this._projectMarks.get(id);
            if (!mark) {
                const initial = projectInitial(title);
                mark = initial;
                for (let suffix = 2; used.has(mark); suffix++)
                    mark = `${initial}${suffix}`;
                this._projectMarks.set(id, mark);
                used.add(mark);
            }
            return {id, title, recording, mark};
        });
    }

    _addGroup({key, dash, parent, side, boxes}) {
        const group = new ProjectStack(dash, side, (id, action, timestamp) => this._act(id, action, timestamp));
        if (dash) {
            parent.insert_child_above(group, dash._box);
            dash.connectObject('icon-size-changed', () => group.setIconSize(dash.iconSize), group);
        } else {
            // Use the panel's indicator area, outside its application sorting and drag targets.
            parent.insert_child_at_index(group, 0);
            const vertical = side === St.Side.LEFT || side === St.Side.RIGHT;
            const syncSize = () => {
                const scale = St.ThemeContext.get_for_stage(global.stage).scale_factor;
                group.setIconSize(key.geom?.iconSize / scale || 24);
            };
            key.connectObject(vertical ? 'notify::width' : 'notify::height', syncSize, group);
            syncSize();
            for (const box of boxes)
                box?.connectObject('notify::visible', () => this._queueReconcile(), group);
        }
        this._groups.set(key, group);
        group.connect('destroy', () => {
            this._groups.delete(key);
        });
        group.show(false);
        return group;
    }
}
