from dataclasses import dataclass
import glob
import os
import struct

try:
    from evdev import InputDevice, ecodes
except ImportError as exc:
    raise RuntimeError(
        "Missing python3-evdev. Run './install.sh' or 'sudo btplay start' to install dependencies."
    ) from exc

BUS_LABELS = {
    0x03: "USB",
    0x05: "Bluetooth",
    0x06: "Virtual",
    0x11: "Built-in",
    0x18: "Built-in",
    0x19: "Built-in",
}

TOUCHPAD_NAME_TOKENS = ("touchpad", "trackpad", "synaptics", "elan")
WORD_BITS = struct.calcsize("P") * 8


@dataclass(frozen=True)
class KeyboardInfo:
    path: str
    by_id: str
    name: str
    bus_type: str
    is_external: bool
    kind: str = "keyboard"


def validate_device_path(path):
    real = os.path.realpath(path)
    if not real.startswith("/dev/input/"):
        raise ValueError(f"Invalid input device path: {path}")
    if not os.path.exists(real):
        raise FileNotFoundError(f"Input device does not exist: {path}")
    return real


def _by_id_map():
    mapping = {}
    by_id_dir = "/dev/input/by-id"
    if not os.path.isdir(by_id_dir):
        return mapping
    try:
        entries = sorted(os.listdir(by_id_dir))
    except OSError:
        return mapping
    for entry in entries:
        full_path = os.path.join(by_id_dir, entry)
        real_path = os.path.realpath(full_path)
        if real_path not in mapping or entry.endswith("-kbd") or entry.endswith("-mouse"):
            mapping[real_path] = full_path
    return mapping


def _supports_full_keyboard(dev):
    caps = dev.capabilities(verbose=False)
    keys = set(caps.get(ecodes.EV_KEY, []))
    return ecodes.KEY_W in keys and ecodes.KEY_A in keys and ecodes.KEY_SPACE in keys


def _supports_mouse(dev):
    caps = dev.capabilities(verbose=False)
    rels = set(caps.get(ecodes.EV_REL, []))
    keys = set(caps.get(ecodes.EV_KEY, []))
    return ecodes.REL_X in rels and ecodes.REL_Y in rels and ecodes.BTN_LEFT in keys


def _is_external_device(name, bustype):
    lower_name = (name or "").lower()
    if any(token in lower_name for token in TOUCHPAD_NAME_TOKENS):
        return False
    return bustype in (0x03, 0x05)


def _sysfs_has_bit(cap_text, bit):
    words = [int(w, 16) for w in cap_text.strip().split() if w]
    idx = bit // WORD_BITS
    if idx >= len(words):
        return False
    word = words[len(words) - 1 - idx]
    return bool((word >> (bit % WORD_BITS)) & 1)


def _inspect_sysfs_device(event_path):
    event_name = os.path.basename(event_path)
    sys_dev_dir = f"/sys/class/input/{event_name}/device"
    if not os.path.isdir(sys_dev_dir):
        return None
    try:
        with open(os.path.join(sys_dev_dir, "name"), "r", encoding="utf-8") as handle:
            name = handle.read().strip()
        with open(os.path.join(sys_dev_dir, "id/bustype"), "r", encoding="utf-8") as handle:
            bustype = int(handle.read().strip(), 16)
        with open(os.path.join(sys_dev_dir, "capabilities/key"), "r", encoding="utf-8") as handle:
            key_cap = handle.read()
        with open(os.path.join(sys_dev_dir, "capabilities/rel"), "r", encoding="utf-8") as handle:
            rel_cap = handle.read()
    except (OSError, ValueError):
        return None

    is_kbd = (
        _sysfs_has_bit(key_cap, ecodes.KEY_W)
        and _sysfs_has_bit(key_cap, ecodes.KEY_A)
        and _sysfs_has_bit(key_cap, ecodes.KEY_SPACE)
    )
    is_mouse = (
        _sysfs_has_bit(rel_cap, ecodes.REL_X)
        and _sysfs_has_bit(rel_cap, ecodes.REL_Y)
        and _sysfs_has_bit(key_cap, ecodes.BTN_LEFT)
    )
    return name, bustype, is_kbd, is_mouse


def _discover_by_kind(kind="keyboard", include_all=False):
    by_id_lookup = _by_id_map()
    devices = []
    permission_denied = False

    for path in sorted(glob.glob("/dev/input/event*")):
        dev = None
        name = None
        bustype = None
        is_kbd = False
        is_mouse = False

        try:
            dev = InputDevice(path)
            is_kbd = _supports_full_keyboard(dev)
            is_mouse = _supports_mouse(dev)
            bustype = dev.info.bustype
            name = dev.name or "Unknown Input Device"
        except PermissionError:
            sys_info = _inspect_sysfs_device(path)
            if sys_info is None:
                permission_denied = True
                continue
            name, bustype, is_kbd, is_mouse = sys_info
        except OSError:
            continue
        finally:
            if dev is not None:
                try:
                    dev.close()
                except OSError:
                    pass

        if not include_all:
            if kind == "keyboard" and not is_kbd:
                continue
            if kind == "mouse" and not is_mouse:
                continue
            if kind == "any" and not (is_kbd or is_mouse):
                continue

        bus_label = BUS_LABELS.get(bustype, f"Bus-{bustype:#x}")
        dev_kind = "keyboard" if is_kbd else ("mouse" if is_mouse else "other")
        real = os.path.realpath(path)
        devices.append(
            KeyboardInfo(
                path=path,
                by_id=by_id_lookup.get(real, ""),
                name=name or "Unknown Input Device",
                bus_type=bus_label,
                is_external=_is_external_device(name, bustype),
                kind=dev_kind,
            )
        )

    devices.sort(key=lambda item: (0 if item.is_external else 1, item.path))
    return devices, permission_denied


def discover_keyboards(include_all=False):
    return _discover_by_kind(kind="keyboard", include_all=include_all)


def discover_mice(include_all=False):
    return _discover_by_kind(kind="mouse", include_all=include_all)


def select_device_interactive(devices, label="keyboard"):
    if not devices:
        raise FileNotFoundError(f"No {label} input devices detected")

    plural = "mice" if label == "mouse" else f"{label}s"
    print(f"\nDetected {plural}:")
    for idx, dev in enumerate(devices, start=1):
        tag = f"[{dev.bus_type}]"
        id_hint = f" ({os.path.basename(dev.by_id)})" if dev.by_id else ""
        print(f"  {idx}. {tag:<11} {dev.name} — {dev.path}{id_hint}")

    default_idx = 1
    while True:
        raw = input(f"Select {label} [1-{len(devices)}] (default {default_idx}): ").strip()
        if not raw:
            return devices[default_idx - 1]
        if raw.isdigit():
            choice = int(raw)
            if 1 <= choice <= len(devices):
                return devices[choice - 1]
        print("Invalid selection. Enter a number from the list.")


def select_keyboard_interactive(keyboards):
    return select_device_interactive(keyboards, label="keyboard")


def _resolve_input_device(
    kind,
    matcher,
    label,
    by_id="",
    saved_path="",
    name_match="",
    explicit_path=None,
    interactive=False,
    allow_builtin_fallback=True,
):
    if explicit_path:
        real = validate_device_path(explicit_path)
        return InputDevice(real)

    if by_id and os.path.exists(by_id):
        dev = InputDevice(validate_device_path(by_id))
        if matcher(dev):
            return dev
        dev.close()

    devices, permission_denied = _discover_by_kind(kind=kind, include_all=False)
    if not devices:
        if permission_denied:
            raise PermissionError(
                "Permission denied accessing /dev/input/event*. Run with sudo."
            )
        raise FileNotFoundError(f"No {label} input device found")

    if saved_path:
        for item in devices:
            if item.path == saved_path:
                return InputDevice(validate_device_path(item.path))

    clean_match = (name_match or "").strip().lower()
    if clean_match:
        for item in devices:
            if clean_match in item.name.lower():
                return InputDevice(validate_device_path(item.path))

    external = [item for item in devices if item.is_external]
    if len(external) == 1:
        return InputDevice(validate_device_path(external[0].path))

    if interactive:
        pool = external if (external and not allow_builtin_fallback) else devices
        if pool:
            chosen = select_device_interactive(pool, label=label)
            return InputDevice(validate_device_path(chosen.path))

    if external:
        return InputDevice(validate_device_path(external[0].path))
    if allow_builtin_fallback:
        return InputDevice(validate_device_path(devices[0].path))
    raise FileNotFoundError(f"No external {label} input device found")


def resolve_keyboard_device(config, explicit_path=None, interactive=False):
    return _resolve_input_device(
        kind="keyboard",
        matcher=_supports_full_keyboard,
        label="keyboard",
        by_id=config.get("device_by_id") or "",
        saved_path=config.get("device_path") or "",
        name_match=config.get("device_name_match") or "",
        explicit_path=explicit_path,
        interactive=interactive,
        allow_builtin_fallback=True,
    )


def resolve_mouse_device(config, explicit_path=None, interactive=False):
    return _resolve_input_device(
        kind="mouse",
        matcher=_supports_mouse,
        label="mouse",
        by_id=config.get("mouse_by_id") or "",
        saved_path=config.get("mouse_path") or "",
        name_match=config.get("mouse_name_match") or "",
        explicit_path=explicit_path,
        interactive=interactive,
        allow_builtin_fallback=False,
    )
