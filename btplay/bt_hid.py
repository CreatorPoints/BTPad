import os
import re
import selectors
import socket
import subprocess
import threading
import time
import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib
from btplay.hid_descriptor import build_sdp_record

HID_UUID = "00001124-0000-1000-8000-00805f9b34fb"
PROFILE_PATH = "/btplay/profile"
AGENT_PATH = "/btplay/agent"
PSM_CTRL = 17
PSM_INTR = 19
GAMEPAD_CLASS = "0x000508"
KBM_CLASS = "0x0005C0"


class BluezInputConflictError(RuntimeError):
    pass


def sanitize_device_name(name):
    cleaned = "".join(ch for ch in str(name) if ch.isprintable() and ch not in "\r\n\t")
    cleaned = cleaned.strip()
    if not cleaned:
        raise ValueError("Bluetooth device name cannot be empty")
    if len(cleaned.encode("utf-8")) > 64:
        raise ValueError("Bluetooth device name must be at most 64 bytes")
    return cleaned


def _trust_device(bus, device_path):
    try:
        props = dbus.Interface(
            bus.get_object("org.bluez", device_path),
            "org.freedesktop.DBus.Properties",
        )
        props.Set("org.bluez.Device1", "Trusted", dbus.Boolean(True))
    except dbus.DBusException:
        pass


def list_bonded_phones(bus=None):
    owned_bus = bus or dbus.SystemBus()
    manager = dbus.Interface(
        owned_bus.get_object("org.bluez", "/"),
        "org.freedesktop.DBus.ObjectManager",
    )
    phones = []
    for path, interfaces in manager.GetManagedObjects().items():
        dev = interfaces.get("org.bluez.Device1")
        if dev is None or not bool(dev.get("Paired", False)):
            continue
        icon = str(dev.get("Icon", ""))
        if icon in ("phone", ""):
            phones.append(
                {
                    "path": str(path),
                    "address": str(dev.get("Address", "")),
                    "name": str(dev.get("Alias") or dev.get("Name") or "Unknown"),
                    "trusted": bool(dev.get("Trusted", False)),
                    "connected": bool(dev.get("Connected", False)),
                }
            )
    return phones


def remove_bonded_devices(mac_address=None):
    bus = dbus.SystemBus()
    adapter_path = _find_adapter(bus)
    adapter = dbus.Interface(bus.get_object("org.bluez", adapter_path), "org.bluez.Adapter1")
    manager = dbus.Interface(
        bus.get_object("org.bluez", "/"),
        "org.freedesktop.DBus.ObjectManager",
    )
    removed = []
    target_mac = mac_address.strip().upper() if mac_address else None
    for path, interfaces in manager.GetManagedObjects().items():
        dev = interfaces.get("org.bluez.Device1")
        if dev is None:
            continue
        addr = str(dev.get("Address", "")).upper()
        icon = str(dev.get("Icon", ""))
        if target_mac:
            if addr != target_mac:
                continue
        elif not bool(dev.get("Paired", False)) or icon not in ("phone", ""):
            continue
        try:
            adapter.RemoveDevice(path)
            removed.append(f"{dev.get('Alias') or addr} ({addr})")
        except dbus.DBusException:
            pass
    return removed


class HidProfile(dbus.service.Object):
    def __init__(self, bus, path):
        super().__init__(bus, path)

    @dbus.service.method("org.bluez.Profile1", in_signature="", out_signature="")
    def Release(self):
        pass

    @dbus.service.method("org.bluez.Profile1", in_signature="oha{sv}", out_signature="")
    def NewConnection(self, path, fd, properties):
        raw_fd = fd.take()
        os.close(raw_fd)

    @dbus.service.method("org.bluez.Profile1", in_signature="o", out_signature="")
    def RequestDisconnection(self, path):
        pass


class HidPairingAgent(dbus.service.Object):
    def __init__(self, bus, path, on_log):
        super().__init__(bus, path)
        self.bus = bus
        self.on_log = on_log

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Release(self):
        pass

    @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        _trust_device(self.bus, device)
        if uuid.lower() != HID_UUID:
            raise dbus.DBusException("org.bluez.Error.Rejected", "Service rejected")
        self.on_log(f"Authorized HID connection for {device}")

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="s")
    def RequestPinCode(self, device):
        _trust_device(self.bus, device)
        return "0000"

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        _trust_device(self.bus, device)
        return dbus.UInt32(0)

    @dbus.service.method("org.bluez.Agent1", in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered):
        pass

    @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
    def DisplayPinCode(self, device, pincode):
        pass

    @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        _trust_device(self.bus, device)
        self.on_log(f"Confirmed pairing for {device} (passkey {passkey:06d})")

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        _trust_device(self.bus, device)
        self.on_log(f"Authorized pairing for {device}")

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Cancel(self):
        pass


def _find_adapter(bus):
    manager = dbus.Interface(
        bus.get_object("org.bluez", "/"),
        "org.freedesktop.DBus.ObjectManager",
    )
    objects = manager.GetManagedObjects()
    for path, interfaces in objects.items():
        if "org.bluez.Adapter1" in interfaces:
            return path
    raise RuntimeError("No Bluetooth adapter found")


def _read_adapter_class(adapter_name):
    if not re.fullmatch(r"hci\d+", adapter_name):
        raise ValueError(f"Invalid adapter name: {adapter_name}")
    result = subprocess.run(
        ["hciconfig", adapter_name],
        capture_output=True,
        text=True,
        check=True,
    )
    match = re.search(r"Class:\s*(0x[0-9a-fA-F]+)", result.stdout)
    return match.group(1) if match else None


def _set_adapter_class(adapter_name, dev_class):
    if not re.fullmatch(r"hci\d+", adapter_name):
        raise ValueError(f"Invalid adapter name: {adapter_name}")
    if not re.fullmatch(r"0x[0-9a-fA-F]{6}", dev_class):
        raise ValueError(f"Invalid device class: {dev_class}")
    subprocess.run(["hciconfig", adapter_name, "class", dev_class], check=True)


class BluetoothGamepadServer:
    def __init__(
        self,
        device_name="Default BTPlay",
        on_log=None,
        get_report_cb=None,
        on_disconnect=None,
        mode="gamepad",
    ):
        self.device_name = sanitize_device_name(device_name)
        self.mode = mode
        self.on_log = on_log or (lambda msg: None)
        if get_report_cb is not None:
            self.get_report_cb = get_report_cb
        elif mode == "kbm":
            self.get_report_cb = lambda report_id=1: (
                b"\x02\x00\x00\x00\x00"
                if report_id == 2
                else b"\x01\x00\x00\x00\x00\x00\x00\x00\x00"
            )
        else:
            self.get_report_cb = lambda _report_id=1: b"\x01\x00\x00\x08\x80\x80\x80\x80\x00\x00"
        self.on_disconnect = on_disconnect
        self._bus = None
        self._mainloop = None
        self._loop_thread = None
        self._adapter_path = None
        self._adapter_name = None
        self._adapter_props = None
        self._adapter_addr = None
        self._orig_alias = None
        self._orig_class = None
        self._orig_discoverable = None
        self._target_class = KBM_CLASS if mode == "kbm" else GAMEPAD_CLASS
        self._class_signal_match = None
        self._profile_mgr = None
        self._agent_mgr = None
        self._profile = None
        self._agent = None
        self._sock_ctrl = None
        self._sock_intr = None
        self._client_ctrl = None
        self._client_intr = None
        self._client_addr = None
        self._client_lock = threading.Lock()
        self._stop_event = threading.Event()
        self._ctrl_thread = None
        self._protocol_mode = 1
        self._idle_rate = 0

    def _set_adapter_prop(self, name, value, retries=10):
        for attempt in range(retries):
            try:
                self._adapter_props.Set("org.bluez.Adapter1", name, value)
                return
            except dbus.DBusException as exc:
                err = exc.get_dbus_name() or ""
                if err in ("org.bluez.Error.Busy", "org.bluez.Error.InProgress") and attempt < retries - 1:
                    time.sleep(0.3)
                    continue
                raise

    def _apply_target_class(self):
        if self._adapter_name:
            try:
                _set_adapter_class(self._adapter_name, self._target_class)
            except Exception:
                pass

    def _on_adapter_props_changed(self, interface, changed, _invalidated):
        if self._stop_event.is_set() or interface != "org.bluez.Adapter1":
            return
        if "Class" in changed:
            val = int(changed["Class"])
            if val != int(self._target_class, 16):
                self._apply_target_class()

    def start(self):
        self._stop_event.clear()
        dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
        dbus.mainloop.glib.threads_init()
        self._bus = dbus.SystemBus()
        self._adapter_path = _find_adapter(self._bus)
        self._adapter_name = self._adapter_path.rsplit("/", 1)[-1]
        self._adapter_props = dbus.Interface(
            self._bus.get_object("org.bluez", self._adapter_path),
            "org.freedesktop.DBus.Properties",
        )

        self._orig_alias = str(self._adapter_props.Get("org.bluez.Adapter1", "Alias"))
        self._orig_discoverable = bool(
            self._adapter_props.Get("org.bluez.Adapter1", "Discoverable")
        )
        self._adapter_addr = str(self._adapter_props.Get("org.bluez.Adapter1", "Address"))
        self._orig_class = _read_adapter_class(self._adapter_name)

        self._mainloop = GLib.MainLoop()
        self._loop_thread = threading.Thread(target=self._mainloop.run, daemon=True)
        self._loop_thread.start()

        if not bool(self._adapter_props.Get("org.bluez.Adapter1", "Powered")):
            self._set_adapter_prop("Powered", dbus.Boolean(True))
        self._set_adapter_prop("Pairable", dbus.Boolean(True))
        self._set_adapter_prop("PairableTimeout", dbus.UInt32(0))
        self._set_adapter_prop("Alias", dbus.String(self.device_name))
        self._set_adapter_prop("DiscoverableTimeout", dbus.UInt32(0))
        self._set_adapter_prop("Discoverable", dbus.Boolean(True))

        for phone in list_bonded_phones(self._bus):
            if not phone["trusted"]:
                _trust_device(self._bus, phone["path"])

        self._profile_mgr = dbus.Interface(
            self._bus.get_object("org.bluez", "/org/bluez"),
            "org.bluez.ProfileManager1",
        )
        self._agent_mgr = dbus.Interface(
            self._bus.get_object("org.bluez", "/org/bluez"),
            "org.bluez.AgentManager1",
        )

        self._profile = HidProfile(self._bus, PROFILE_PATH)
        self._agent = HidPairingAgent(self._bus, AGENT_PATH, self.on_log)

        self._agent_mgr.RegisterAgent(AGENT_PATH, "NoInputNoOutput")
        self._agent_mgr.RequestDefaultAgent(AGENT_PATH)

        opts = {
            "Name": self.device_name,
            "AutoConnect": dbus.Boolean(True),
            "RequireAuthentication": dbus.Boolean(False),
            "RequireAuthorization": dbus.Boolean(False),
            "ServiceRecord": build_sdp_record(self.device_name, mode=self.mode),
        }
        try:
            self._profile_mgr.RegisterProfile(PROFILE_PATH, HID_UUID, opts)
        except dbus.DBusException as exc:
            self.stop()
            if "UUID already registered" in str(exc) or "NotPermitted" in str(exc):
                raise BluezInputConflictError(
                    "BlueZ input plugin is claiming HID UUID (0x1124)"
                ) from exc
            raise

        self._class_signal_match = self._bus.add_signal_receiver(
            self._on_adapter_props_changed,
            dbus_interface="org.freedesktop.DBus.Properties",
            signal_name="PropertiesChanged",
            path=self._adapter_path,
        )
        self._apply_target_class()

        try:
            self._sock_ctrl = socket.socket(
                socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP
            )
            self._sock_intr = socket.socket(
                socket.AF_BLUETOOTH, socket.SOCK_SEQPACKET, socket.BTPROTO_L2CAP
            )
            self._sock_ctrl.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._sock_intr.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            self._sock_ctrl.bind((self._adapter_addr, PSM_CTRL))
            self._sock_intr.bind((self._adapter_addr, PSM_INTR))
            self._sock_ctrl.listen(1)
            self._sock_intr.listen(1)
        except OSError:
            self.stop()
            raise

    def set_discoverable(self, enabled):
        if self._adapter_props is not None:
            try:
                self._adapter_props.Set(
                    "org.bluez.Adapter1", "Discoverable", dbus.Boolean(enabled)
                )
            except dbus.DBusException:
                pass
            if enabled:
                self._apply_target_class()

    def wait_for_connection(self):
        self.close_client()
        self.set_discoverable(True)
        self._apply_target_class()
        self.on_log(
            f"Advertising '{self.device_name}' ({self._adapter_addr}, class {self._target_class}). "
            "Pair or connect from your phone Bluetooth settings..."
        )
        phones = list_bonded_phones(self._bus)
        if phones:
            names = ", ".join(p["name"] for p in phones)
            self.on_log(
                f"Previously paired phones: {names}. "
                "If pairing fails, click 'Reset BT Pairings' (or run 'sudo btplay bluez forget') and unpair on your phone."
            )

        selector = selectors.DefaultSelector()
        selector.register(self._sock_ctrl, selectors.EVENT_READ)
        selector.register(self._sock_intr, selectors.EVENT_READ)

        pending_ctrl = None
        pending_intr = None
        pending_addr = None

        try:
            while not self._stop_event.is_set():
                events = selector.select(timeout=0.5)
                for key, _ in events:
                    if key.fileobj is self._sock_ctrl:
                        conn, addr = self._sock_ctrl.accept()
                        peer = addr[0]
                        if pending_addr and pending_addr != peer:
                            _safe_close(pending_ctrl)
                            _safe_close(pending_intr)
                            pending_ctrl = None
                            pending_intr = None
                        pending_addr = peer
                        _safe_close(pending_ctrl)
                        pending_ctrl = conn
                        self.on_log(f"Control channel connected: {peer}")
                    elif key.fileobj is self._sock_intr:
                        conn, addr = self._sock_intr.accept()
                        peer = addr[0]
                        if pending_addr and pending_addr != peer:
                            _safe_close(pending_ctrl)
                            _safe_close(pending_intr)
                            pending_ctrl = None
                            pending_intr = None
                        pending_addr = peer
                        _safe_close(pending_intr)
                        pending_intr = conn
                        self.on_log(f"Interrupt channel connected: {peer}")

                if pending_ctrl is not None and pending_intr is not None:
                    _tune_hid_socket(pending_intr)
                    with self._client_lock:
                        self._client_ctrl = pending_ctrl
                        self._client_intr = pending_intr
                        self._client_addr = pending_addr
                    self.set_discoverable(False)
                    self._ctrl_thread = threading.Thread(
                        target=self._control_loop,
                        args=(pending_ctrl,),
                        daemon=True,
                    )
                    self._ctrl_thread.start()
                    return self._client_addr
        finally:
            selector.close()
            if self._client_ctrl is None:
                _safe_close(pending_ctrl)
                _safe_close(pending_intr)

        return None

    def _control_loop(self, ctrl_sock):
        ctrl_sock.settimeout(0.5)
        while not self._stop_event.is_set():
            with self._client_lock:
                if self._client_ctrl is not ctrl_sock:
                    break
            try:
                data = ctrl_sock.recv(256)
            except socket.timeout:
                continue
            except OSError:
                break

            if not data:
                break

            response = self._handle_hid_control(data)
            if response is not None:
                try:
                    ctrl_sock.send(response)
                except OSError:
                    break

        disconnected = False
        addr = None
        with self._client_lock:
            if self._client_ctrl is ctrl_sock:
                addr = self._client_addr
                self._close_client_unlocked()
                disconnected = True
        if disconnected:
            self.on_log(f"Device disconnected: {addr}")
            if self.on_disconnect is not None:
                self.on_disconnect()

    def _handle_hid_control(self, data):
        header = data[0]
        msg_type = header & 0xF0
        param = header & 0x0F

        if msg_type == 0x10:
            if param == 0x05:
                self.close_client()
            return None
        if msg_type == 0x40:
            report_type = param & 0x03
            if report_type == 0x01:
                report_id = data[1] if len(data) >= 2 else 1
                try:
                    payload = self.get_report_cb(report_id)
                except TypeError:
                    payload = self.get_report_cb()
                return bytes([0xA1]) + payload
            return b"\x02"
        if msg_type == 0x50:
            return b"\x00"
        if msg_type == 0x60:
            return bytes([0xA0, self._protocol_mode & 0x01])
        if msg_type == 0x70:
            self._protocol_mode = param & 0x01
            return b"\x00"
        if msg_type == 0x80:
            return bytes([0xA0, self._idle_rate & 0xFF])
        if msg_type == 0x90:
            if len(data) >= 2:
                self._idle_rate = data[1]
            return b"\x00"
        return b"\x03"

    def is_connected(self):
        with self._client_lock:
            return self._client_intr is not None and self._client_ctrl is not None

    def send_report(self, packet):
        disconnected = False
        with self._client_lock:
            if self._client_intr is None:
                return False
            try:
                self._client_intr.send(packet)
                return True
            except OSError:
                self._close_client_unlocked()
                disconnected = True
        if disconnected and self.on_disconnect is not None:
            self.on_disconnect()
        return False

    def _close_client_unlocked(self):
        _safe_close(self._client_ctrl)
        _safe_close(self._client_intr)
        self._client_ctrl = None
        self._client_intr = None
        self._client_addr = None

    def close_client(self):
        with self._client_lock:
            self._close_client_unlocked()

    def stop(self):
        self._stop_event.set()
        if self._class_signal_match is not None:
            try:
                self._class_signal_match.remove()
            except Exception:
                pass
            self._class_signal_match = None
        self.close_client()
        _safe_close(self._sock_ctrl)
        _safe_close(self._sock_intr)
        self._sock_ctrl = None
        self._sock_intr = None

        if self._profile_mgr is not None:
            try:
                self._profile_mgr.UnregisterProfile(PROFILE_PATH)
            except dbus.DBusException:
                pass
        if self._agent_mgr is not None:
            try:
                self._agent_mgr.UnregisterAgent(AGENT_PATH)
            except dbus.DBusException:
                pass
        for obj in (self._profile, self._agent):
            if obj is not None:
                try:
                    obj.remove_from_connection()
                except Exception:
                    pass

        if self._adapter_props is not None:
            try:
                if self._orig_discoverable is not None:
                    self._adapter_props.Set(
                        "org.bluez.Adapter1",
                        "Discoverable",
                        dbus.Boolean(self._orig_discoverable),
                    )
                if self._orig_alias is not None:
                    self._adapter_props.Set(
                        "org.bluez.Adapter1",
                        "Alias",
                        dbus.String(self._orig_alias),
                    )
            except dbus.DBusException:
                pass

        if self._adapter_name and self._orig_class:
            try:
                _set_adapter_class(self._adapter_name, self._orig_class)
            except Exception:
                pass

        if self._mainloop is not None:
            try:
                self._mainloop.quit()
            except Exception:
                pass


def _tune_hid_socket(sock):
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_PRIORITY, 6)
    except OSError:
        pass
    try:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 4096)
    except OSError:
        pass


def _safe_close(sock):
    if sock is not None:
        try:
            sock.close()
        except OSError:
            pass
