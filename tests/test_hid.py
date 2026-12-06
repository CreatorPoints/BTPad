import unittest
from btplay.hid_descriptor import (
    HID_REPORT_DESCRIPTOR,
    KBM_HID_REPORT_DESCRIPTOR,
    GamepadState,
    KeyboardMouseState,
    build_sdp_record,
)


class TestHidDescriptor(unittest.TestCase):
    def test_descriptor_and_packet_encoding(self):
        state = GamepadState()
        self.assertEqual(len(HID_REPORT_DESCRIPTOR), 90)

        state.apply_actions(["LS_UP", "LS_RIGHT", "R2"])
        pkt = state.to_interrupt_packet()
        self.assertEqual(len(pkt), 11)
        self.assertEqual(pkt[0], 0xA1)
        self.assertEqual(pkt[1], 0x01)
        self.assertEqual(state.lx, 255)
        self.assertEqual(state.ly, 0)
        self.assertNotEqual(state.buttons & (1 << 9), 0)
        self.assertEqual(state.r2_axis, 255)

        state.apply_actions(["R1", "X", "L2", "A"])
        self.assertNotEqual(state.buttons & (1 << 7), 0)
        self.assertNotEqual(state.buttons & (1 << 3), 0)
        self.assertNotEqual(state.buttons & (1 << 8), 0)
        self.assertNotEqual(state.buttons & (1 << 0), 0)
        self.assertEqual(state.l2_axis, 255)

        state.apply_actions(["RS_UP", "RS_LEFT", "DPAD_UP"])
        self.assertEqual(state.rx, 0)
        self.assertEqual(state.ry, 0)
        self.assertEqual(state.hat, 0)

        state.apply_actions([])
        self.assertEqual(state.lx, 128)
        self.assertEqual(state.ly, 128)
        self.assertEqual(state.rx, 128)
        self.assertEqual(state.ry, 128)
        self.assertEqual(state.hat, 8)
        self.assertEqual(state.buttons, 0)
        self.assertEqual(state.l2_axis, 0)
        self.assertEqual(state.r2_axis, 0)

    def test_kbm_descriptor_and_packets(self):
        self.assertGreater(len(KBM_HID_REPORT_DESCRIPTOR), 60)
        kbm = KeyboardMouseState()
        kbm.modifiers = 0x02
        kbm.keys = [0x1A, 0x2C]
        kbd_pkt = kbm.to_keyboard_packet()
        self.assertEqual(kbd_pkt, bytes([0xA1, 0x01, 0x02, 0x00, 0x1A, 0x2C, 0, 0, 0, 0]))

        kbm.mouse_buttons = 0x03
        mouse_pkt = kbm.to_mouse_packet(dx=200, dy=-200, wheel=1)
        self.assertEqual(mouse_pkt, bytes([0xA1, 0x02, 0x03, 127, 0x81, 1]))

    def test_sdp_record_escapes_device_name_and_supports_kbm(self):
        record = build_sdp_record(name='Pad <"&>', provider='BTPlay & Co')
        self.assertIn("Pad &lt;\"&amp;&gt;", record)
        self.assertIn("BTPlay &amp; Co", record)
        self.assertIn(HID_REPORT_DESCRIPTOR.hex(), record)
        self.assertIn('<uint8 value="0x08" />', record)

        kbm_record = build_sdp_record(name="Minecraft BTPlay", mode="kbm")
        self.assertIn("Minecraft BTPlay", kbm_record)
        self.assertIn(KBM_HID_REPORT_DESCRIPTOR.hex(), kbm_record)
        self.assertIn('<uint8 value="0xc0" />', kbm_record)


if __name__ == "__main__":
    unittest.main()
