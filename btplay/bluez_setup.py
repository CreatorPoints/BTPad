import os
import subprocess
import time
from btplay.deps import find_bluetoothd_binary

DROPIN_DIR = "/etc/systemd/system/bluetooth.service.d"
DROPIN_FILE = os.path.join(DROPIN_DIR, "btplay.conf")
LEGACY_DROPIN_FILE = os.path.join(DROPIN_DIR, "btgamepad.conf")


def _dropin_content():
    bluetoothd_bin = find_bluetoothd_binary() or "/usr/libexec/bluetooth/bluetoothd"
    return (
        "[Service]\n"
        "ExecStart=\n"
        f"ExecStart={bluetoothd_bin} --noplugin=input\n"
    )


def _active_dropin_file():
    for path in (DROPIN_FILE, LEGACY_DROPIN_FILE):
        if os.path.exists(path):
            try:
                with open(path, "r", encoding="utf-8") as handle:
                    if "--noplugin=input" in handle.read():
                        return path
            except OSError:
                pass
    return None


def is_gamepad_bluez_configured():
    return _active_dropin_file() is not None


def get_bluez_status():
    active_file = _active_dropin_file()
    service_active = False
    try:
        res = subprocess.run(
            ["systemctl", "is-active", "bluetooth"],
            capture_output=True,
            text=True,
            check=False,
        )
        service_active = res.stdout.strip() == "active"
    except OSError:
        pass
    return {
        "configured": active_file is not None,
        "dropin_file": active_file or DROPIN_FILE,
        "service_active": service_active,
    }


def _wait_for_bluez(timeout=15.0):
    import dbus

    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            bus = dbus.SystemBus()
            obj_mgr = dbus.Interface(
                bus.get_object("org.bluez", "/"),
                "org.freedesktop.DBus.ObjectManager",
            )
            objects = obj_mgr.GetManagedObjects()
            for _, interfaces in objects.items():
                adapter = interfaces.get("org.bluez.Adapter1")
                if adapter is not None and bool(adapter.get("Powered", False)):
                    time.sleep(0.3)
                    return
        except dbus.DBusException:
            pass
        time.sleep(0.25)
    raise TimeoutError("Timed out waiting for BlueZ adapter to become ready")


def enable_gamepad_mode():
    if os.geteuid() != 0:
        raise PermissionError("Root privileges required to configure BlueZ")

    os.makedirs(DROPIN_DIR, mode=0o755, exist_ok=True)
    if os.path.exists(LEGACY_DROPIN_FILE) and LEGACY_DROPIN_FILE != DROPIN_FILE:
        os.remove(LEGACY_DROPIN_FILE)
    with open(DROPIN_FILE, "w", encoding="utf-8") as handle:
        handle.write(_dropin_content())
    os.chmod(DROPIN_FILE, 0o644)

    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "restart", "bluetooth"], check=True)
    _wait_for_bluez()


def restore_normal_mode():
    if os.geteuid() != 0:
        raise PermissionError("Root privileges required to restore BlueZ")

    for path in (DROPIN_FILE, LEGACY_DROPIN_FILE):
        if os.path.exists(path):
            os.remove(path)
    if os.path.isdir(DROPIN_DIR) and not os.listdir(DROPIN_DIR):
        os.rmdir(DROPIN_DIR)

    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "restart", "bluetooth"], check=True)
    _wait_for_bluez()
