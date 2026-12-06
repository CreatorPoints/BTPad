import struct
from xml.sax.saxutils import escape

REPORT_ID = 0x01
KBM_KEYBOARD_REPORT_ID = 0x01
KBM_MOUSE_REPORT_ID = 0x02

_GAMEPAD_PAYLOAD_STRUCT = struct.Struct("<BHBBBBBBB")
_GAMEPAD_PACKET_STRUCT = struct.Struct("<BBHBBBBBBB")
_KBM_KBD_PAYLOAD_STRUCT = struct.Struct("<BBBBBBBBB")
_KBM_KBD_PACKET_STRUCT = struct.Struct("<BBBBBBBBBB")
_KBM_MOUSE_PAYLOAD_STRUCT = struct.Struct("<BBbbb")
_KBM_MOUSE_PACKET_STRUCT = struct.Struct("<BBBbbb")

HID_REPORT_DESCRIPTOR = bytes([
    0x05, 0x01,
    0x09, 0x05,
    0xA1, 0x01,
    0x85, 0x01,
    0x05, 0x09,
    0x19, 0x01,
    0x29, 0x10,
    0x15, 0x00,
    0x25, 0x01,
    0x75, 0x01,
    0x95, 0x10,
    0x81, 0x02,
    0x05, 0x01,
    0x09, 0x39,
    0x15, 0x00,
    0x25, 0x07,
    0x35, 0x00,
    0x46, 0x3B, 0x01,
    0x65, 0x14,
    0x75, 0x04,
    0x95, 0x01,
    0x81, 0x42,
    0x75, 0x04,
    0x95, 0x01,
    0x81, 0x03,
    0x05, 0x01,
    0x09, 0x30,
    0x09, 0x31,
    0x09, 0x32,
    0x09, 0x35,
    0x15, 0x00,
    0x26, 0xFF, 0x00,
    0x75, 0x08,
    0x95, 0x04,
    0x81, 0x02,
    0x05, 0x02,
    0x09, 0xC5,
    0x09, 0xC4,
    0x15, 0x00,
    0x26, 0xFF, 0x00,
    0x75, 0x08,
    0x95, 0x02,
    0x81, 0x02,
    0xC0,
])

KBM_HID_REPORT_DESCRIPTOR = bytes([
    0x05, 0x01,
    0x09, 0x06,
    0xA1, 0x01,
    0x85, 0x01,
    0x05, 0x07,
    0x19, 0xE0,
    0x29, 0xE7,
    0x15, 0x00,
    0x25, 0x01,
    0x75, 0x01,
    0x95, 0x08,
    0x81, 0x02,
    0x95, 0x01,
    0x75, 0x08,
    0x81, 0x03,
    0x95, 0x05,
    0x75, 0x01,
    0x05, 0x08,
    0x19, 0x01,
    0x29, 0x05,
    0x91, 0x02,
    0x95, 0x01,
    0x75, 0x03,
    0x91, 0x03,
    0x95, 0x06,
    0x75, 0x08,
    0x15, 0x00,
    0x26, 0xFF, 0x00,
    0x05, 0x07,
    0x19, 0x00,
    0x29, 0xFF,
    0x81, 0x00,
    0xC0,
    0x05, 0x01,
    0x09, 0x02,
    0xA1, 0x01,
    0x85, 0x02,
    0x09, 0x01,
    0xA1, 0x00,
    0x05, 0x09,
    0x19, 0x01,
    0x29, 0x05,
    0x15, 0x00,
    0x25, 0x01,
    0x95, 0x05,
    0x75, 0x01,
    0x81, 0x02,
    0x95, 0x01,
    0x75, 0x03,
    0x81, 0x03,
    0x05, 0x01,
    0x09, 0x30,
    0x09, 0x31,
    0x09, 0x38,
    0x15, 0x81,
    0x25, 0x7F,
    0x75, 0x08,
    0x95, 0x03,
    0x81, 0x06,
    0xC0,
    0xC0,
])

BUTTON_BITS = {
    "A": 0,
    "B": 1,
    "X": 3,
    "Y": 4,
    "L1": 6,
    "R1": 7,
    "L2": 8,
    "R2": 9,
    "SELECT": 10,
    "START": 11,
    "MODE": 12,
    "THUMBL": 13,
    "THUMBR": 14,
}

HAT_TABLE = {
    (0, -1): 0,
    (1, -1): 1,
    (1, 0): 2,
    (1, 1): 3,
    (0, 1): 4,
    (-1, 1): 5,
    (-1, 0): 6,
    (-1, -1): 7,
    (0, 0): 8,
}


class GamepadState:
    __slots__ = ("buttons", "hat", "lx", "ly", "rx", "ry", "l2_axis", "r2_axis")

    def __init__(self):
        self.buttons = 0
        self.hat = 8
        self.lx = 128
        self.ly = 128
        self.rx = 128
        self.ry = 128
        self.l2_axis = 0
        self.r2_axis = 0

    def reset(self):
        self.buttons = 0
        self.hat = 8
        self.lx = 128
        self.ly = 128
        self.rx = 128
        self.ry = 128
        self.l2_axis = 0
        self.r2_axis = 0

    def apply_actions(self, active_actions):
        self.reset()
        lx_dir = 0
        ly_dir = 0
        rx_dir = 0
        ry_dir = 0
        hat_x = 0
        hat_y = 0

        for action in active_actions:
            bit = BUTTON_BITS.get(action)
            if bit is not None:
                self.buttons |= 1 << bit
                if action == "L2":
                    self.l2_axis = 255
                elif action == "R2":
                    self.r2_axis = 255
            elif action == "LS_LEFT":
                lx_dir -= 1
            elif action == "LS_RIGHT":
                lx_dir += 1
            elif action == "LS_UP":
                ly_dir -= 1
            elif action == "LS_DOWN":
                ly_dir += 1
            elif action == "RS_LEFT":
                rx_dir -= 1
            elif action == "RS_RIGHT":
                rx_dir += 1
            elif action == "RS_UP":
                ry_dir -= 1
            elif action == "RS_DOWN":
                ry_dir += 1
            elif action == "DPAD_LEFT":
                hat_x -= 1
            elif action == "DPAD_RIGHT":
                hat_x += 1
            elif action == "DPAD_UP":
                hat_y -= 1
            elif action == "DPAD_DOWN":
                hat_y += 1

        self.lx = _axis_value(lx_dir)
        self.ly = _axis_value(ly_dir)
        self.rx = _axis_value(rx_dir)
        self.ry = _axis_value(ry_dir)
        self.hat = HAT_TABLE.get((_clamp_dir(hat_x), _clamp_dir(hat_y)), 8)

    def to_report_payload(self):
        return _GAMEPAD_PAYLOAD_STRUCT.pack(
            REPORT_ID,
            self.buttons,
            self.hat & 0x0F,
            self.lx,
            self.ly,
            self.rx,
            self.ry,
            self.l2_axis,
            self.r2_axis,
        )

    def to_interrupt_packet(self):
        return _GAMEPAD_PACKET_STRUCT.pack(
            0xA1,
            REPORT_ID,
            self.buttons,
            self.hat & 0x0F,
            self.lx,
            self.ly,
            self.rx,
            self.ry,
            self.l2_axis,
            self.r2_axis,
        )


class KeyboardMouseState:
    __slots__ = ("modifiers", "keys", "mouse_buttons")

    def __init__(self):
        self.modifiers = 0
        self.keys = []
        self.mouse_buttons = 0

    def reset(self):
        self.modifiers = 0
        self.keys = []
        self.mouse_buttons = 0

    def to_keyboard_payload(self):
        k = self.keys
        n = len(k)
        return _KBM_KBD_PAYLOAD_STRUCT.pack(
            KBM_KEYBOARD_REPORT_ID,
            self.modifiers & 0xFF,
            0,
            k[0] if n > 0 else 0,
            k[1] if n > 1 else 0,
            k[2] if n > 2 else 0,
            k[3] if n > 3 else 0,
            k[4] if n > 4 else 0,
            k[5] if n > 5 else 0,
        )

    def to_keyboard_packet(self):
        k = self.keys
        n = len(k)
        return _KBM_KBD_PACKET_STRUCT.pack(
            0xA1,
            KBM_KEYBOARD_REPORT_ID,
            self.modifiers & 0xFF,
            0,
            k[0] if n > 0 else 0,
            k[1] if n > 1 else 0,
            k[2] if n > 2 else 0,
            k[3] if n > 3 else 0,
            k[4] if n > 4 else 0,
            k[5] if n > 5 else 0,
        )

    def to_mouse_payload(self, dx=0, dy=0, wheel=0):
        return _KBM_MOUSE_PAYLOAD_STRUCT.pack(
            KBM_MOUSE_REPORT_ID,
            self.mouse_buttons & 0x1F,
            _clamp_s8(dx),
            _clamp_s8(dy),
            _clamp_s8(wheel),
        )

    def to_mouse_packet(self, dx=0, dy=0, wheel=0):
        return _KBM_MOUSE_PACKET_STRUCT.pack(
            0xA1,
            KBM_MOUSE_REPORT_ID,
            self.mouse_buttons & 0x1F,
            _clamp_s8(dx),
            _clamp_s8(dy),
            _clamp_s8(wheel),
        )


def _clamp_s8(val):
    if val < -127:
        return -127
    if val > 127:
        return 127
    return int(val)


def _clamp_dir(val):
    if val < 0:
        return -1
    if val > 0:
        return 1
    return 0


def _axis_value(direction):
    if direction < 0:
        return 0
    if direction > 0:
        return 255
    return 128


def build_sdp_record(name="Default BTPlay", provider="BTPlay", mode="gamepad"):
    if mode == "kbm":
        descriptor_hex = KBM_HID_REPORT_DESCRIPTOR.hex()
        service_desc = "Wireless Keyboard and Mouse"
        subclass_hex = "0xc0"
    else:
        descriptor_hex = HID_REPORT_DESCRIPTOR.hex()
        service_desc = "Wireless Gamepad Controller"
        subclass_hex = "0x08"

    safe_name = escape(name)
    safe_provider = escape(provider)
    return (
        '<?xml version="1.0" encoding="UTF-8" ?>\n'
        "<record>\n"
        '  <attribute id="0x0001"><sequence><uuid value="0x1124" /></sequence></attribute>\n'
        '  <attribute id="0x0004"><sequence>'
        '<sequence><uuid value="0x0100" /><uint16 value="0x0011" /></sequence>'
        '<sequence><uuid value="0x0011" /></sequence>'
        "</sequence></attribute>\n"
        '  <attribute id="0x0005"><sequence><uuid value="0x1002" /></sequence></attribute>\n'
        '  <attribute id="0x0006"><sequence>'
        '<uint16 value="0x656e" /><uint16 value="0x006a" /><uint16 value="0x0100" />'
        "</sequence></attribute>\n"
        '  <attribute id="0x0009"><sequence>'
        '<sequence><uuid value="0x1124" /><uint16 value="0x0100" /></sequence>'
        "</sequence></attribute>\n"
        '  <attribute id="0x000d"><sequence><sequence>'
        '<sequence><uuid value="0x0100" /><uint16 value="0x0013" /></sequence>'
        '<sequence><uuid value="0x0011" /></sequence>'
        "</sequence></sequence></attribute>\n"
        f'  <attribute id="0x0100"><text value="{safe_name}" /></attribute>\n'
        f'  <attribute id="0x0101"><text value="{service_desc}" /></attribute>\n'
        f'  <attribute id="0x0102"><text value="{safe_provider}" /></attribute>\n'
        '  <attribute id="0x0200"><uint16 value="0x0100" /></attribute>\n'
        '  <attribute id="0x0201"><uint16 value="0x0111" /></attribute>\n'
        f'  <attribute id="0x0202"><uint8 value="{subclass_hex}" /></attribute>\n'
        '  <attribute id="0x0203"><uint8 value="0x00" /></attribute>\n'
        '  <attribute id="0x0204"><boolean value="true" /></attribute>\n'
        '  <attribute id="0x0205"><boolean value="true" /></attribute>\n'
        '  <attribute id="0x0206"><sequence><sequence>'
        '<uint8 value="0x22" />'
        f'<text encoding="hex" value="{descriptor_hex}" />'
        "</sequence></sequence></attribute>\n"
        '  <attribute id="0x0207"><sequence>'
        '<sequence><uint16 value="0x0409" /><uint16 value="0x0100" /></sequence>'
        "</sequence></attribute>\n"
        '  <attribute id="0x020b"><uint16 value="0x0100" /></attribute>\n'
        '  <attribute id="0x020c"><uint16 value="0x0c80" /></attribute>\n'
        '  <attribute id="0x020d"><boolean value="true" /></attribute>\n'
        '  <attribute id="0x020e"><boolean value="false" /></attribute>\n'
        '  <attribute id="0x020f"><uint16 value="0x0640" /></attribute>\n'
        '  <attribute id="0x0210"><uint16 value="0x0320" /></attribute>\n'
        "</record>\n"
    )
