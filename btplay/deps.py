import importlib
import os
import shutil
import subprocess

REQUIRED_MODULES = ("dbus", "gi.repository.GLib", "evdev", "cryptography")
REQUIRED_COMMANDS = ("hciconfig", "systemctl")

PACKAGE_MANAGERS = (
    (
        "apt-get",
        ["apt-get", "update"],
        ["apt-get", "install", "-y", "python3-dbus", "python3-gi", "python3-evdev", "python3-cryptography", "bluez"],
        {"DEBIAN_FRONTEND": "noninteractive"},
    ),
    (
        "dnf",
        None,
        ["dnf", "install", "-y", "python3-dbus", "python3-gobject", "python3-evdev", "python3-cryptography", "bluez", "bluez-deprecated"],
        {},
    ),
    (
        "pacman",
        None,
        ["pacman", "-Sy", "--noconfirm", "--needed", "python-dbus", "python-gobject", "python-evdev", "python-cryptography", "bluez", "bluez-utils"],
        {},
    ),
    (
        "zypper",
        None,
        ["zypper", "--non-interactive", "install", "python3-dbus-python", "python3-gobject", "python3-evdev", "python3-cryptography", "bluez", "bluez-deprecated"],
        {},
    ),
)


def find_bluetoothd_binary():
    for candidate in (
        "/usr/libexec/bluetooth/bluetoothd",
        "/usr/lib/bluetooth/bluetoothd",
        shutil.which("bluetoothd"),
    ):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def detect_package_manager():
    for manager, _, _, _ in PACKAGE_MANAGERS:
        if shutil.which(manager) is not None:
            return manager
    return None


def missing_dependencies():
    missing = []
    for mod in REQUIRED_MODULES:
        try:
            importlib.import_module(mod)
        except ImportError:
            missing.append(f"python:{mod}")
    for cmd in REQUIRED_COMMANDS:
        if shutil.which(cmd) is None:
            missing.append(f"bin:{cmd}")
    if find_bluetoothd_binary() is None:
        missing.append("bin:bluetoothd")
    return missing


def _run_privileged(cmd, extra_env):
    env = os.environ.copy()
    env.update(extra_env)
    full_cmd = cmd if os.geteuid() == 0 else ["sudo", *cmd]
    subprocess.run(full_cmd, check=True, env=env)


def install_dependencies():
    for manager, pre_cmd, install_cmd, extra_env in PACKAGE_MANAGERS:
        if shutil.which(manager) is None:
            continue
        if pre_cmd is not None:
            _run_privileged(pre_cmd, extra_env)
        _run_privileged(install_cmd, extra_env)
        return manager
    raise RuntimeError(
        "Unsupported package manager. Install python3-dbus, python3-gi, python3-evdev, and bluez manually."
    )


def ensure_dependencies(force=False):
    missing = missing_dependencies()
    if not missing and not force:
        return False
    if missing:
        print(f"Missing dependencies detected: {', '.join(missing)}")
    print("Installing required system dependencies...")
    manager = install_dependencies()
    importlib.invalidate_caches()
    still_missing = missing_dependencies()
    if still_missing:
        raise RuntimeError(
            f"Dependencies still missing after {manager} install: {', '.join(still_missing)}"
        )
    print("All dependencies installed.")
    return True
