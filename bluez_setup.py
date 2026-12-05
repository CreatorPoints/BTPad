import os
import subprocess
import time
import dbus

DROPIN_DIR = "/etc/systemd/system/bluetooth.service.d"
DROPIN_FILE = os.path.join(DROPIN_DIR, "btgamepad.conf")
DROPIN_CONTENT = (
    "[Service]\n"
    "ExecStart=\n"
    "ExecStart=/usr/libexec/bluetooth/bluetoothd --noplugin=input\n"
)


def is_gamepad_bluez_configured():
    if os.path.exists(DROPIN_FILE):
        try:
            with open(DROPIN_FILE, "r", encoding="utf-8") as handle:
                if "--noplugin=input" in handle.read():
                    return True
        except OSError:
            pass
    return False


def _wait_for_bluez(timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            bus = dbus.SystemBus()
            bus.get_object("org.bluez", "/org/bluez")
            return
        except dbus.DBusException:
            time.sleep(0.25)
    raise TimeoutError("Timed out waiting for BlueZ service to restart")


def enable_gamepad_mode():
    if os.geteuid() != 0:
        raise PermissionError("Root privileges required to configure BlueZ")

    os.makedirs(DROPIN_DIR, mode=0o755, exist_ok=True)
    with open(DROPIN_FILE, "w", encoding="utf-8") as handle:
        handle.write(DROPIN_CONTENT)
    os.chmod(DROPIN_FILE, 0o644)

    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "restart", "bluetooth"], check=True)
    _wait_for_bluez()


def restore_normal_mode():
    if os.geteuid() != 0:
        raise PermissionError("Root privileges required to restore BlueZ")

    if os.path.exists(DROPIN_FILE):
        os.remove(DROPIN_FILE)
    if os.path.isdir(DROPIN_DIR) and not os.listdir(DROPIN_DIR):
        os.rmdir(DROPIN_DIR)

    subprocess.run(["systemctl", "daemon-reload"], check=True)
    subprocess.run(["systemctl", "restart", "bluetooth"], check=True)
    _wait_for_bluez()
