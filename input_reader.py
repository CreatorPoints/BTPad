import json
import os
import selectors
from evdev import InputDevice, ecodes, list_devices
from hid_descriptor import BUTTON_BITS, GamepadState

AXIS_ACTIONS = {
    "LS_UP",
    "LS_DOWN",
    "LS_LEFT",
    "LS_RIGHT",
    "RS_UP",
    "RS_DOWN",
    "RS_LEFT",
    "RS_RIGHT",
    "DPAD_UP",
    "DPAD_DOWN",
    "DPAD_LEFT",
    "DPAD_RIGHT",
}

VALID_ACTIONS = set(BUTTON_BITS.keys()) | AXIS_ACTIONS


def load_keymap(path):
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)

    if not isinstance(data, dict) or "bindings" not in data:
        raise ValueError("Invalid keymap file structure")

    bindings = data["bindings"]
    if not isinstance(bindings, dict):
        raise ValueError("Keymap bindings must be an object")

    code_map = {}
    for key_name, action in bindings.items():
        if not isinstance(key_name, str) or key_name not in ecodes.ecodes:
            raise ValueError(f"Unknown evdev key name: {key_name}")
        if action not in VALID_ACTIONS:
            raise ValueError(f"Unknown gamepad action: {action}")
        code_map[ecodes.ecodes[key_name]] = action

    return {
        "device_by_id": data.get("device_by_id", ""),
        "device_name_match": data.get("device_name_match", ""),
        "code_map": code_map,
        "bindings": bindings,
    }


def _supports_full_keyboard(dev):
    caps = dev.capabilities(verbose=False)
    keys = set(caps.get(ecodes.EV_KEY, []))
    return ecodes.KEY_W in keys and ecodes.KEY_J in keys and ecodes.KEY_SPACE in keys


def find_keyboard_device(config, explicit_path=None):
    if explicit_path:
        dev = InputDevice(os.path.realpath(explicit_path))
        return dev

    by_id = config.get("device_by_id")
    if by_id and os.path.exists(by_id):
        dev = InputDevice(os.path.realpath(by_id))
        if _supports_full_keyboard(dev):
            return dev
        dev.close()

    name_match = (config.get("device_name_match") or "").lower()
    candidates = []
    for path in sorted(list_devices()):
        dev = None
        try:
            dev = InputDevice(path)
            if not _supports_full_keyboard(dev):
                dev.close()
                continue
            if name_match and name_match in dev.name.lower():
                return dev
            candidates.append(dev)
        except OSError:
            if dev is not None:
                dev.close()

    if candidates:
        for extra in candidates[1:]:
            extra.close()
        return candidates[0]

    raise FileNotFoundError("No external keyboard input device found")


class KeyboardController:
    def __init__(self, device, code_map, grab=True):
        self.device = device
        self.code_map = code_map
        self.grab = grab
        self.pressed_codes = set()
        self.state = GamepadState()
        self._stop_read_fd, self._stop_write_fd = os.pipe()
        self._grabbed = False

    def stop(self):
        try:
            os.write(self._stop_write_fd, b"\x01")
        except OSError:
            pass

    def close(self):
        if self._grabbed:
            try:
                self.device.ungrab()
            except OSError:
                pass
            self._grabbed = False
        try:
            self.device.close()
        except OSError:
            pass
        for fd in (self._stop_read_fd, self._stop_write_fd):
            try:
                os.close(fd)
            except OSError:
                pass

    def run(self, on_state_change):
        if self.grab:
            self.device.grab()
            self._grabbed = True

        selector = selectors.DefaultSelector()
        selector.register(self.device.fd, selectors.EVENT_READ)
        selector.register(self._stop_read_fd, selectors.EVENT_READ)

        last_packet = None
        try:
            while True:
                events = selector.select()
                for key, _ in events:
                    if key.fd == self._stop_read_fd:
                        return
                    for event in self.device.read():
                        if event.type != ecodes.EV_KEY or event.value not in (0, 1):
                            continue
                        if event.code not in self.code_map:
                            continue
                        if event.value == 1:
                            self.pressed_codes.add(event.code)
                        else:
                            self.pressed_codes.discard(event.code)

                        active_actions = [
                            self.code_map[code]
                            for code in self.pressed_codes
                            if code in self.code_map
                        ]
                        self.state.apply_actions(active_actions)
                        packet = self.state.to_interrupt_packet()
                        if packet != last_packet:
                            last_packet = packet
                            on_state_change(self.state, packet, active_actions)
        finally:
            selector.close()
            self.state.reset()
            self.pressed_codes.clear()
            self.close()
