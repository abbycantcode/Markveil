import Gio from 'gi://Gio';
import GLib from 'gi://GLib';
import Meta from 'gi://Meta';

import {Extension} from 'resource:///org/gnome/shell/extensions/extension.js';
import * as Main from 'resource:///org/gnome/shell/ui/main.js';
import {ProjectDock, projectPickerName} from './projectDock.js';

const CLIPBOARD = Meta.SelectionType.SELECTION_CLIPBOARD;
const BRIDGE = 'dev.abby.markveil.GnomeClipboard';
const RECEIVER = 'dev.abby.markveil.ClipboardHistory';
const MAX_BYTES = 1024 * 1024;
const TEXT_TYPES = ['utf8_string', 'text/plain;charset=utf-8', 'text/plain', 'string'];
const EXCLUDED = new Set([
    'x-kde-passwordmanagerhint', 'application/x-kde-passwordmanagerhint',
    'application/x-keepassxc', 'org.nspasteboard.concealedtype',
    'application/x-clipboard-confidential',
]);

const XML = `
<node>
  <interface name="${BRIDGE}">
    <method name="Configure">
      <arg type="b" direction="in"/>
      <arg type="u" direction="in"/>
      <arg type="u" direction="in"/>
      <arg type="b" direction="out"/>
    </method>
    <method name="ConfigureProject">
      <arg type="b" direction="in"/>
      <arg type="u" direction="in"/>
      <arg type="u" direction="in"/>
      <arg type="b" direction="out"/>
    </method>
    <method name="CaptureCurrent">
      <arg type="u" direction="in"/>
    </method>
    <method name="Restore">
      <arg type="ay" direction="in"/>
      <arg type="b" direction="out"/>
    </method>
    <signal name="LockChanged"><arg type="b"/></signal>
  </interface>
</node>`;

function plainTarget(types) {
    if (types.length > 256)
        return null;
    const offered = new Map(types.map(type => [type.toLowerCase(), type]));
    if ([...EXCLUDED].some(type => offered.has(type)))
        return null;
    return TEXT_TYPES.map(type => offered.get(type)).find(Boolean) ?? null;
}

export default class MarkveilClipboard extends Extension {
    enable() {
        const pickerName = projectPickerName();
        this._projectDock = new ProjectDock(pickerName);
        if (!Meta.is_wayland_compositor() || !GLib.getenv('WAYLAND_DISPLAY'))
            return;
        this._selection = global.display.get_selection();
        this._bus = Gio.DBus.session;
        this._consent = Gio.File.new_for_path(GLib.build_filenamev([
            GLib.get_user_config_dir(), 'autostart', 'dev.abby.markveil.history.desktop',
        ]));
        this._bridgeName = `${BRIDGE}.${pickerName.split('.').pop()}`;
        this._pickerName = pickerName;
        this._pickerPath = '/' + this._pickerName.replaceAll('.', '/') + '/Clipboard';
        this._bridgePath = '/' + this._bridgeName.replaceAll('.', '/');
        this._client = null;
        this._enabled = false;
        this._projectConsent = false;
        this._locked = this._isLocked();
        this._limit = 65536;
        this._generation = 0;
        this._ownerSignal = 0;
        this._owner = null;
        this._ownedSource = null;
        this._ownedSignal = 0;
        this._pending = null;
        this._queued = null;
        this._delivery = null;
        this._sessionSignal = Main.sessionMode.connect('updated', () => this._sessionChanged());
        this._clientWatch = Gio.bus_watch_name_on_connection(
            this._bus, this._pickerName, Gio.BusNameWatcherFlags.NONE,
            (_bus, _name, owner) => {
                if (this._client && this._client !== owner)
                    this._disconnectClient();
            },
            () => this._disconnectClient());
        this._export = Gio.DBusExportedObject.wrapJSObject(XML, this);
        this._export.export(this._bus, this._bridgePath);
        this._nameOwner = Gio.bus_own_name_on_connection(
            this._bus, this._bridgeName, Gio.BusNameOwnerFlags.NONE, null, null);
    }

    disable() {
        this._projectDock?.destroy();
        this._projectDock = null;
        if (!this._bus)
            return;
        this._disconnectClient();
        Gio.bus_unwatch_name(this._clientWatch);
        Gio.bus_unown_name(this._nameOwner);
        this._export.unexport();
        Main.sessionMode.disconnect(this._sessionSignal);
        this._selection = null;
        this._releaseRestored();
        this._bus = null;
    }

    _isLocked() {
        return Main.sessionMode.isLocked || Main.sessionMode.isGreeter || Main.screenShield?.locked === true;
    }

    _checkClient(invocation) {
        const sender = invocation.get_sender();
        let actual = null;
        try {
            const reply = this._bus.call_sync(
                'org.freedesktop.DBus', '/org/freedesktop/DBus', 'org.freedesktop.DBus',
                'GetNameOwner', new GLib.Variant('(s)', [this._pickerName]),
                new GLib.VariantType('(s)'), Gio.DBusCallFlags.NO_AUTO_START, 500, null);
            [actual] = reply.deep_unpack();
        } catch {
            // No authorized history process for this session.
        }
        if (actual !== sender) {
            invocation.return_dbus_error(`${BRIDGE}.Unauthorized`, 'History session is unavailable.');
            return false;
        }
        if (this._client && this._client !== sender)
            this._disconnectClient();
        this._client = sender;
        return true;
    }

    _hasConsent() {
        return this._projectConsent || this._consent.query_exists(null);
    }

    ConfigureAsync(params, invocation) {
        this._configure(params, invocation, false);
    }

    ConfigureProjectAsync(params, invocation) {
        this._configure(params, invocation, true);
    }

    _configure([enabled, limit, generation], invocation, project) {
        if (!this._checkClient(invocation))
            return;
        this._projectConsent = project && enabled;
        if (enabled && !this._hasConsent()) {
            this._disconnectClient();
            invocation.return_dbus_error(`${BRIDGE}.Disabled`, 'Markveil capture is disabled.');
            return;
        }
        this._cancel();
        this._generation = generation;
        this._limit = Math.min(Math.max(limit, 1024), MAX_BYTES);
        this._enabled = enabled;
        this._locked = this._isLocked();
        this._setObserver();
        invocation.return_value(new GLib.Variant('(b)', [this._locked]));
    }

    CaptureCurrentAsync([generation], invocation) {
        if (!this._checkClient(invocation))
            return;
        if (!this._isLocked() && this._hasConsent() && generation === this._generation) {
            this._cancel();
            this._enqueue(true, this._owner, this._selection.get_mimetypes(CLIPBOARD));
            this._setObserver();
        }
        invocation.return_value(null);
    }

    RestoreAsync([bytes], invocation) {
        if (!this._checkClient(invocation))
            return;
        let restored = false;
        if (!this._isLocked() && this._hasConsent() &&
            bytes.length > 0 && bytes.length <= MAX_BYTES && !bytes.includes(0)) {
            try {
                const source = Meta.SelectionSourceMemory.new(
                    'text/plain;charset=utf-8', new GLib.Bytes(bytes));
                this._releaseRestored();
                this._ownedSource = source;
                this._ownedSignal = source.connect('deactivated', () => this._releaseRestored());
                this._selection.set_owner(CLIPBOARD, source);
                restored = true;
            } catch {
                this._releaseRestored();
            }
        }
        invocation.return_value(new GLib.Variant('(b)', [restored]));
    }

    _releaseRestored() {
        if (this._ownedSignal)
            this._ownedSource.disconnect(this._ownedSignal);
        this._ownedSignal = 0;
        this._ownedSource = null;
    }

    _setObserver() {
        const active = this._enabled || this._pending?.explicit || this._queued?.explicit;
        const enabled = active && !this._locked && this._client;
        if (enabled && !this._ownerSignal) {
            this._ownerSignal = this._selection.connect(
                'owner-changed', (_selection, type, source) => this._ownerChanged(type, source));
        } else if (!enabled && this._ownerSignal) {
            this._selection.disconnect(this._ownerSignal);
            this._ownerSignal = 0;
            this._owner = null;
        }
    }

    _disconnectClient() {
        this._client = null;
        this._projectConsent = false;
        this._enabled = false;
        this._cancel();
        this._setObserver();
    }

    _sessionChanged() {
        const locked = this._isLocked();
        if (locked === this._locked)
            return;
        this._locked = locked;
        this._cancel();
        this._setObserver();
        if (this._client)
            this._bus.emit_signal(this._client, this._bridgePath, BRIDGE,
                'LockChanged', new GLib.Variant('(b)', [locked]));
    }

    _ownerChanged(type, source) {
        if (type !== CLIPBOARD)
            return;
        this._cancel();
        this._owner = source;
        if (source && source === this._ownedSource)
            return;
        this._releaseRestored();
        if (!this._isLocked() && this._enabled)
            this._enqueue(false, source, source?.get_mimetypes() ?? []);
        this._setObserver();
    }

    _cancel() {
        this._queued = null;
        if (this._pending)
            this._pending.cancellable.cancel();
    }

    _enqueue(explicit, owner, types) {
        this._queued = {explicit, owner, target: plainTarget(types), generation: this._generation};
        this._pump();
    }

    _pump() {
        if (this._pending || this._delivery || !this._queued || !this._client || this._isLocked())
            return;
        if (!this._hasConsent()) {
            this._disconnectClient();
            return;
        }
        const next = this._queued;
        this._queued = null;
        if (!next.target) {
            this._deliver(next, 'unavailable', new Uint8Array());
            return;
        }
        const output = Gio.MemoryOutputStream.new_resizable();
        const cancellable = new Gio.Cancellable();
        const timeout = GLib.timeout_add(GLib.PRIORITY_DEFAULT, 1200, () => {
            next.timedOut = true;
            next.timeout = 0;
            cancellable.cancel();
            return GLib.SOURCE_REMOVE;
        });
        Object.assign(next, {output, cancellable, timeout, timedOut: false});
        this._pending = next;
        this._selection.transfer_async(CLIPBOARD, next.target, this._limit + 1,
            output, cancellable, (selection, result) => this._finish(next, selection, result));
    }

    _finish(request, selection, result) {
        if (request.timeout)
            GLib.source_remove(request.timeout);
        let bytes = new Uint8Array();
        let status = '';
        try {
            selection.transfer_finish(result);
            request.output.close(null);
            bytes = request.output.steal_as_bytes().get_data();
            if (bytes.length > this._limit) {
                bytes = new Uint8Array();
                status = 'oversize';
            }
        } catch {
            status = request.timedOut ? 'timeout' : 'unavailable';
        }
        if (this._pending !== request)
            return;
        this._pending = null;
        const valid = this._client && !this._isLocked() && this._hasConsent() &&
            request.generation === this._generation &&
            request.owner === this._owner &&
            (!request.cancellable.is_cancelled() || request.timedOut);
        if (valid)
            this._deliver(request, status || (request.target.toLowerCase() === 'string' ? 'latin-1' : 'utf-8'), bytes);
        this._pump();
        if (this._selection)
            this._setObserver();
    }

    _deliver(request, status, bytes) {
        const marker = {};
        this._delivery = marker;
        this._bus.call(this._client, this._pickerPath, RECEIVER, 'BridgeOffer',
            new GLib.Variant('(ubsay)', [request.generation, request.explicit, status, bytes]),
            null, Gio.DBusCallFlags.NO_AUTO_START, 1200, null, (bus, result) => {
                try {
                    bus.call_finish(result);
                } catch {
                    // The receiving session has gone away or stopped responding.
                }
                if (this._delivery === marker) {
                    this._delivery = null;
                    this._pump();
                }
            });
    }
}
