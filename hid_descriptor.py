import struct
from xml.sax.saxutils import escape

REPORT_ID = 0x01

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
            if action in BUTTON_BITS:
                self.buttons |= 1 << BUTTON_BITS[action]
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
        return struct.pack(
            "<BHBBBBBBB",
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
        return b"\xA1" + self.to_report_payload()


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


def build_sdp_record(name="eFootball BT Gamepad", provider="BTPad"):
    descriptor_hex = HID_REPORT_DESCRIPTOR.hex()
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
        '  <attribute id="0x0101"><text value="Wireless Gamepad Controller" /></attribute>\n'
        f'  <attribute id="0x0102"><text value="{safe_provider}" /></attribute>\n'
        '  <attribute id="0x0200"><uint16 value="0x0100" /></attribute>\n'
        '  <attribute id="0x0201"><uint16 value="0x0111" /></attribute>\n'
        '  <attribute id="0x0202"><uint8 value="0x08" /></attribute>\n'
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
