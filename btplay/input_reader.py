import json
import os
import selectors
import time
from evdev import ecodes
from btplay.hid_descriptor import BUTTON_BITS, GamepadState, KeyboardMouseState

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
VALID_MODES = ("gamepad", "kbm")

EVDEV_TO_HID_MODIFIER = {
    ecodes.KEY_LEFTCTRL: 0x01,
    ecodes.KEY_LEFTSHIFT: 0x02,
    ecodes.KEY_LEFTALT: 0x04,
    ecodes.KEY_LEFTMETA: 0x08,
    ecodes.KEY_RIGHTCTRL: 0x10,
    ecodes.KEY_RIGHTSHIFT: 0x20,
    ecodes.KEY_RIGHTALT: 0x40,
    ecodes.KEY_RIGHTMETA: 0x80,
}

EVDEV_TO_HID_KEY = {
    ecodes.KEY_A: 0x04,
    ecodes.KEY_B: 0x05,
    ecodes.KEY_C: 0x06,
    ecodes.KEY_D: 0x07,
    ecodes.KEY_E: 0x08,
    ecodes.KEY_F: 0x09,
    ecodes.KEY_G: 0x0A,
    ecodes.KEY_H: 0x0B,
    ecodes.KEY_I: 0x0C,
    ecodes.KEY_J: 0x0D,
    ecodes.KEY_K: 0x0E,
    ecodes.KEY_L: 0x0F,
    ecodes.KEY_M: 0x10,
    ecodes.KEY_N: 0x11,
    ecodes.KEY_O: 0x12,
    ecodes.KEY_P: 0x13,
    ecodes.KEY_Q: 0x14,
    ecodes.KEY_R: 0x15,
    ecodes.KEY_S: 0x16,
    ecodes.KEY_T: 0x17,
    ecodes.KEY_U: 0x18,
    ecodes.KEY_V: 0x19,
    ecodes.KEY_W: 0x1A,
    ecodes.KEY_X: 0x1B,
    ecodes.KEY_Y: 0x1C,
    ecodes.KEY_Z: 0x1D,
    ecodes.KEY_1: 0x1E,
    ecodes.KEY_2: 0x1F,
    ecodes.KEY_3: 0x20,
    ecodes.KEY_4: 0x21,
    ecodes.KEY_5: 0x22,
    ecodes.KEY_6: 0x23,
    ecodes.KEY_7: 0x24,
    ecodes.KEY_8: 0x25,
    ecodes.KEY_9: 0x26,
    ecodes.KEY_0: 0x27,
    ecodes.KEY_ENTER: 0x28,
    ecodes.KEY_ESC: 0x29,
    ecodes.KEY_BACKSPACE: 0x2A,
    ecodes.KEY_TAB: 0x2B,
    ecodes.KEY_SPACE: 0x2C,
    ecodes.KEY_MINUS: 0x2D,
    ecodes.KEY_EQUAL: 0x2E,
    ecodes.KEY_LEFTBRACE: 0x2F,
    ecodes.KEY_RIGHTBRACE: 0x30,
    ecodes.KEY_BACKSLASH: 0x31,
    ecodes.KEY_SEMICOLON: 0x33,
    ecodes.KEY_APOSTROPHE: 0x34,
    ecodes.KEY_GRAVE: 0x35,
    ecodes.KEY_COMMA: 0x36,
    ecodes.KEY_DOT: 0x37,
    ecodes.KEY_SLASH: 0x38,
    ecodes.KEY_CAPSLOCK: 0x39,
    ecodes.KEY_F1: 0x3A,
    ecodes.KEY_F2: 0x3B,
    ecodes.KEY_F3: 0x3C,
    ecodes.KEY_F4: 0x3D,
    ecodes.KEY_F5: 0x3E,
    ecodes.KEY_F6: 0x3F,
    ecodes.KEY_F7: 0x40,
    ecodes.KEY_F8: 0x41,
    ecodes.KEY_F9: 0x42,
    ecodes.KEY_F10: 0x43,
    ecodes.KEY_F11: 0x44,
    ecodes.KEY_F12: 0x45,
    ecodes.KEY_SYSRQ: 0x46,
    ecodes.KEY_SCROLLLOCK: 0x47,
    ecodes.KEY_PAUSE: 0x48,
    ecodes.KEY_INSERT: 0x49,
    ecodes.KEY_HOME: 0x4A,
    ecodes.KEY_PAGEUP: 0x4B,
    ecodes.KEY_DELETE: 0x4C,
    ecodes.KEY_END: 0x4D,
    ecodes.KEY_PAGEDOWN: 0x4E,
    ecodes.KEY_RIGHT: 0x4F,
    ecodes.KEY_LEFT: 0x50,
    ecodes.KEY_DOWN: 0x51,
    ecodes.KEY_UP: 0x52,
    ecodes.KEY_NUMLOCK: 0x53,
    ecodes.KEY_KPSLASH: 0x54,
    ecodes.KEY_KPASTERISK: 0x55,
    ecodes.KEY_KPMINUS: 0x56,
    ecodes.KEY_KPPLUS: 0x57,
    ecodes.KEY_KPENTER: 0x58,
    ecodes.KEY_KP1: 0x59,
    ecodes.KEY_KP2: 0x5A,
    ecodes.KEY_KP3: 0x5B,
    ecodes.KEY_KP4: 0x5C,
    ecodes.KEY_KP5: 0x5D,
    ecodes.KEY_KP6: 0x5E,
    ecodes.KEY_KP7: 0x5F,
    ecodes.KEY_KP8: 0x60,
    ecodes.KEY_KP9: 0x61,
    ecodes.KEY_KP0: 0x62,
    ecodes.KEY_KPDOT: 0x63,
    ecodes.KEY_102ND: 0x64,
    ecodes.KEY_COMPOSE: 0x65,
}

MOUSE_BUTTON_BITS = {
    ecodes.BTN_LEFT: 0x01,
    ecodes.BTN_RIGHT: 0x02,
    ecodes.BTN_MIDDLE: 0x04,
    ecodes.BTN_SIDE: 0x08,
    ecodes.BTN_EXTRA: 0x10,
}


def parse_keymap_data(data):
    if not isinstance(data, dict):
        raise ValueError("Invalid keymap file structure")

    mode = str(data.get("mode") or "gamepad").lower()
    if mode not in VALID_MODES:
        raise ValueError(f"Unknown mode '{mode}'. Supported modes: {', '.join(VALID_MODES)}")

    bindings = data.get("bindings", {})
    if not isinstance(bindings, dict):
        raise ValueError("Keymap bindings must be an object")
    if mode == "gamepad" and not bindings:
        raise ValueError("Keymap bindings must be a non-empty object")

    code_map = {}
    clean_bindings = {}
    for key_name, action in bindings.items():
        if not isinstance(key_name, str) or key_name not in ecodes.ecodes:
            raise ValueError(f"Unknown evdev key name: {key_name}")
        if action not in VALID_ACTIONS:
            raise ValueError(f"Unknown gamepad action: {action}")
        code_map[ecodes.ecodes[key_name]] = action
        clean_bindings[key_name] = action

    return {
        "mode": mode,
        "device_by_id": str(data.get("device_by_id") or ""),
        "device_name_match": str(data.get("device_name_match") or ""),
        "code_map": code_map,
        "bindings": clean_bindings,
    }


def load_keymap(path):
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    return parse_keymap_data(data)


class _BaseInputController:
    def __init__(self, devices, grab=True):
        self.devices = [dev for dev in devices if dev is not None]
        self.grab = grab
        self._stop_read_fd, self._stop_write_fd = os.pipe()
        self._grabbed_devices = []

    def stop(self):
        try:
            os.write(self._stop_write_fd, b"\x01")
        except OSError:
            pass

    def _grab_all(self):
        if not self.grab:
            return
        for dev in self.devices:
            dev.grab()
            self._grabbed_devices.append(dev)

    def close(self):
        for dev in self._grabbed_devices:
            try:
                dev.ungrab()
            except OSError:
                pass
        self._grabbed_devices.clear()
        for dev in self.devices:
            try:
                dev.close()
            except OSError:
                pass
        for fd in (self._stop_read_fd, self._stop_write_fd):
            try:
                os.close(fd)
            except OSError:
                pass


class KeyboardController(_BaseInputController):
    def __init__(self, device, code_map, grab=True):
        super().__init__([device], grab=grab)
        self.device = device
        self.code_map = code_map
        self.pressed_codes = set()
        self.state = GamepadState()

    def run(self, on_state_change):
        self._grab_all()
        selector = selectors.DefaultSelector()
        selector.register(self.device.fd, selectors.EVENT_READ)
        selector.register(self._stop_read_fd, selectors.EVENT_READ)

        last_packet = None
        code_map = self.code_map
        pressed = self.pressed_codes
        state = self.state
        ev_key = ecodes.EV_KEY
        ev_syn = ecodes.EV_SYN
        syn_report = ecodes.SYN_REPORT
        key_pause = ecodes.KEY_PAUSE
        key_esc = ecodes.KEY_ESC
        key_rctrl = ecodes.KEY_RIGHTCTRL
        right_ctrl_held = False

        def flush_gamepad():
            nonlocal last_packet
            active_actions = [code_map[c] for c in pressed]
            state.apply_actions(active_actions)
            packet = state.to_interrupt_packet()
            if packet != last_packet:
                last_packet = packet
                on_state_change(state, packet, active_actions)

        try:
            while True:
                events = selector.select()
                for key, _ in events:
                    if key.fd == self._stop_read_fd:
                        return
                    try:
                        raw_events = self.device.read()
                    except OSError:
                        return
                    dirty = False
                    for event in raw_events:
                        etype = event.type
                        if etype == ev_key:
                            val = event.value
                            code = event.code
                            if code == key_rctrl and val in (0, 1):
                                right_ctrl_held = val == 1
                            if val == 1 and (code == key_pause or (code == key_esc and right_ctrl_held)):
                                return
                            if val not in (0, 1):
                                continue
                            if code not in code_map:
                                continue
                            if val == 1:
                                if code not in pressed:
                                    pressed.add(code)
                                    dirty = True
                            elif code in pressed:
                                pressed.discard(code)
                                dirty = True
                        elif etype == ev_syn and event.code == syn_report and dirty:
                            flush_gamepad()
                            dirty = False
                    if dirty:
                        flush_gamepad()
        finally:
            selector.close()
            state.reset()
            pressed.clear()
            self.close()


class KbmController(_BaseInputController):
    def __init__(self, keyboard_device, mouse_device=None, grab=True, mouse_interval=0.006):
        super().__init__([keyboard_device, mouse_device], grab=grab)
        self.keyboard_device = keyboard_device
        self.mouse_device = mouse_device
        self.mouse_interval = mouse_interval
        self.pressed_modifiers = set()
        self.pressed_keys = []
        self.pressed_mouse_buttons = set()
        self.state = KeyboardMouseState()

    def _update_keyboard_state(self):
        mod_mask = 0
        for code in self.pressed_modifiers:
            mod_mask |= EVDEV_TO_HID_MODIFIER[code]
        self.state.modifiers = mod_mask
        self.state.keys = [EVDEV_TO_HID_KEY[code] for code in self.pressed_keys[:6]]

    def _update_mouse_buttons(self):
        mask = 0
        for code in self.pressed_mouse_buttons:
            mask |= MOUSE_BUTTON_BITS[code]
        self.state.mouse_buttons = mask

    def run(self, on_packet):
        self._grab_all()
        selector = selectors.DefaultSelector()
        selector.register(self.keyboard_device.fd, selectors.EVENT_READ, data="kbd")
        if self.mouse_device is not None:
            selector.register(self.mouse_device.fd, selectors.EVENT_READ, data="mouse")
        selector.register(self._stop_read_fd, selectors.EVENT_READ, data="stop")

        last_kbd_packet = None
        pending_dx = 0
        pending_dy = 0
        pending_wheel = 0
        mouse_buttons_dirty = False
        last_mouse_send = 0.0

        ev_key = ecodes.EV_KEY
        ev_rel = ecodes.EV_REL
        ev_syn = ecodes.EV_SYN
        syn_report = ecodes.SYN_REPORT
        rel_x = ecodes.REL_X
        rel_y = ecodes.REL_Y
        rel_wheel = ecodes.REL_WHEEL
        state = self.state
        mod_map = EVDEV_TO_HID_MODIFIER
        key_map = EVDEV_TO_HID_KEY
        btn_map = MOUSE_BUTTON_BITS
        interval = self.mouse_interval

        def flush_keyboard():
            nonlocal last_kbd_packet
            self._update_keyboard_state()
            pkt = state.to_keyboard_packet()
            if pkt != last_kbd_packet:
                last_kbd_packet = pkt
                return on_packet(state, pkt)
            return True

        def flush_mouse(now):
            nonlocal pending_dx, pending_dy, pending_wheel, mouse_buttons_dirty, last_mouse_send
            while pending_dx != 0 or pending_dy != 0 or pending_wheel != 0 or mouse_buttons_dirty:
                step_x = 127 if pending_dx > 127 else (-127 if pending_dx < -127 else pending_dx)
                step_y = 127 if pending_dy > 127 else (-127 if pending_dy < -127 else pending_dy)
                step_w = 127 if pending_wheel > 127 else (-127 if pending_wheel < -127 else pending_wheel)
                pkt = state.to_mouse_packet(dx=step_x, dy=step_y, wheel=step_w)
                if not on_packet(state, pkt):
                    return False
                pending_dx -= step_x
                pending_dy -= step_y
                pending_wheel -= step_w
                mouse_buttons_dirty = False
            last_mouse_send = now
            return True

        try:
            while True:
                timeout = None
                if pending_dx != 0 or pending_dy != 0 or pending_wheel != 0:
                    elapsed = time.monotonic() - last_mouse_send
                    remaining = interval - elapsed
                    timeout = 0.0 if remaining <= 0.0 else remaining

                events = selector.select(timeout=timeout)
                if not events:
                    if not flush_mouse(time.monotonic()):
                        return
                    continue

                for key, _ in events:
                    if key.data == "stop":
                        return
                    if key.data == "kbd":
                        try:
                            raw_events = self.keyboard_device.read()
                        except OSError:
                            return
                        kbd_dirty = False
                        for event in raw_events:
                            etype = event.type
                            if etype == ev_key:
                                val = event.value
                                if val not in (0, 1):
                                    continue
                                code = event.code
                                if val == 1 and (
                                    code == ecodes.KEY_PAUSE
                                    or (
                                        code == ecodes.KEY_ESC
                                        and ecodes.KEY_RIGHTCTRL in self.pressed_modifiers
                                    )
                                ):
                                    return
                                if code in mod_map:
                                    if val == 1:
                                        if code not in self.pressed_modifiers:
                                            self.pressed_modifiers.add(code)
                                            kbd_dirty = True
                                    elif code in self.pressed_modifiers:
                                        self.pressed_modifiers.discard(code)
                                        kbd_dirty = True
                                elif code in key_map:
                                    if val == 1:
                                        if code not in self.pressed_keys:
                                            self.pressed_keys.append(code)
                                            kbd_dirty = True
                                    elif code in self.pressed_keys:
                                        self.pressed_keys.remove(code)
                                        kbd_dirty = True
                            elif etype == ev_syn and event.code == syn_report and kbd_dirty:
                                if not flush_keyboard():
                                    return
                                kbd_dirty = False
                        if kbd_dirty:
                            if not flush_keyboard():
                                return
                    elif key.data == "mouse":
                        try:
                            raw_events = self.mouse_device.read()
                        except OSError:
                            return
                        for event in raw_events:
                            etype = event.type
                            if etype == ev_rel:
                                code = event.code
                                if code == rel_x:
                                    pending_dx += event.value
                                elif code == rel_y:
                                    pending_dy += event.value
                                elif code == rel_wheel:
                                    pending_wheel += event.value
                            elif etype == ev_key and event.value in (0, 1):
                                code = event.code
                                if code in btn_map:
                                    if event.value == 1:
                                        self.pressed_mouse_buttons.add(code)
                                    else:
                                        self.pressed_mouse_buttons.discard(code)
                                    self._update_mouse_buttons()
                                    mouse_buttons_dirty = True
                        if mouse_buttons_dirty:
                            if not flush_mouse(time.monotonic()):
                                return
                        elif pending_dx != 0 or pending_dy != 0 or pending_wheel != 0:
                            now = time.monotonic()
                            if now - last_mouse_send >= interval:
                                if not flush_mouse(now):
                                    return
        finally:
            selector.close()
            state.reset()
            self.pressed_modifiers.clear()
            self.pressed_keys.clear()
            self.pressed_mouse_buttons.clear()
            self.close()
