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

const ProjectItem = GObject.registerClass(
class ProjectItem extends Dash.DashItemContainer {
    _init(id, dash, side, action) {
        super._init();
        this.name = 'markveil-clipboard-project';
        this._side = side;
        this._hoverTimeout = 0;
        this._document = new St.Icon({icon_name: 'text-x-generic-symbolic'});
        this._state = new St.Icon();
        this._badge = new St.Bin({
            child: this._state,
            x_align: Clutter.ActorAlign.END,
            y_align: Clutter.ActorAlign.END,
        });
        const icon = new St.Widget({layout_manager: new Clutter.BinLayout()});
        icon.add_child(this._document);
        icon.add_child(this._badge);
        const button = new St.Button({
            style_class: dash ? 'app-well-app' : 'panel-button',
            child: icon,
            can_focus: true,
            track_hover: true,
        });
        this.setChild(button);

        const manager = new PopupMenu.PopupMenuManager(button);
        button.connect('clicked', () => {
            this._hideTooltip();
            action(id, 'toggle');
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
        const openMenu = () => {
            this._hideTooltip();
            if (!this._menu) {
                // Use the non-reactive wrapper as the source. Enter and Space on the
                // button remain the primary action even after the menu has been opened.
                const menu = new PopupMenu.PopupMenu(this, 0.5, side);
                menu.actor.add_style_class_name('app-menu');
                menu.addAction('Open document', event => action(id, 'open', event?.get_time() ?? 0));
                menu.addAction('Close project', () => action(id, 'close'));
                menu.connect('open-state-changed', (_, opened) => {
                    if (dash?.get_stage())
                        dash._itemMenuStateChanged(this, opened);
                });
                Main.uiGroup.add_child(menu.actor);
                menu.actor.hide();
                manager.addMenu(menu);
                this._menu = menu;
            }
            this._menu.open(BoxPointer.PopupAnimation.FADE);
            this._menu.actor.navigate_focus(null, St.DirectionType.TAB_FORWARD, false);
            return Clutter.EVENT_STOP;
        };
        button.connect('button-press-event', (_, event) =>
            event.get_button() === 3 ? openMenu() : Clutter.EVENT_PROPAGATE);
        button.connect('key-press-event', (_, event) => {
            const key = event.get_key_symbol();
            const shiftF10 = key === Clutter.KEY_F10 && (event.get_state() & Clutter.ModifierType.SHIFT_MASK);
            return key === Clutter.KEY_Menu || shiftF10 ? openMenu() : Clutter.EVENT_PROPAGATE;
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

    update(title, recording) {
        this.setLabelText(`${title} · ${recording ? 'Stop recording' : 'Start recording'}`);
        this._state.icon_name = recording ? 'media-playback-stop-symbolic' : 'media-playback-start-symbolic';
        // Keep the recording target as large as the document icon, including on a narrow panel.
        this._document.opacity = recording ? 0 : 255;
        this._badge.x_align = this._badge.y_align = recording ? Clutter.ActorAlign.FILL : Clutter.ActorAlign.END;
        const color = recording ? '#c22137' : '#35363a';
        this._badge.style = `background-color: ${color}; border-radius: 999px; padding: 3px; color: white;`;
    }

    setIconSize(size) {
        this._document.icon_size = Math.min(size, 48);
        this._state.icon_size = Math.max(10, Math.round(this._document.icon_size / 3));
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

    _refresh() {
        if (!this._owner)
            return;
        const token = ++this._refreshToken;
        this._bus.call(this._owner, this._path, INTERFACE, 'GetProjects', null,
            new GLib.VariantType('(a(ssb))'), Gio.DBusCallFlags.NO_AUTO_START, 2000, this._cancellable,
            (bus, result) => {
                let projects = [];
                try {
                    [projects] = bus.call_finish(result).deep_unpack();
                } catch {
                    // Older history services and services that have exited have no dock state.
                }
                if (token === this._refreshToken) {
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
        const show = !this._locked() && this._projects.length > 0;
        const targets = new Map(show ? hosts.filter(host => host.parent).map(host => [host.key, host]) : []);
        for (const [key, group] of this._groups) {
            if (targets.get(key)?.parent !== group.get_parent())
                group.destroy();
        }
        for (const host of targets.values()) {
            const group = this._groups.get(host.key) ?? this._addGroup(host);
            const current = new Map(group.get_children().map(item => [item.projectId, item]));
            this._projects.forEach(([id, title, recording], index) => {
                const item = current.get(id) ?? new ProjectItem(id, host.dash, host.side,
                    (key, action, timestamp) => this._act(key, action, timestamp));
                item.projectId = id;
                item.update(title, recording);
                if (!item.get_parent()) {
                    group.add_child(item);
                    item.show(false);
                }
                if (group.get_child_at_index(index) !== item)
                    group.set_child_at_index(item, index);
                current.delete(id);
            });
            for (const item of current.values())
                item.destroy();
        }
    }

    _addGroup({key, dash, parent, side, boxes}) {
        const vertical = side === St.Side.LEFT || side === St.Side.RIGHT;
        const group = new St.BoxLayout({name: 'markveil-clipboard-projects', vertical});
        if (dash) {
            parent.insert_child_above(group, dash._box);
            dash.connectObject('icon-size-changed', () => {
                for (const item of group.get_children())
                    item.setIconSize(dash.iconSize);
            }, group);
        } else {
            // Use the panel's indicator area, outside its application sorting and drag targets.
            parent.insert_child_at_index(group, 0);
            for (const box of boxes)
                box?.connectObject('notify::visible', () => this._queueReconcile(), group);
        }
        this._groups.set(key, group);
        group.connect('destroy', () => {
            this._groups.delete(key);
        });
        return group;
    }
}
