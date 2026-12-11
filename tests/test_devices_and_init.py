import io
import os
import tempfile
import types
import unittest
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch
from evdev import ecodes
from btplay import config
from btplay.devices import (
    KeyboardInfo,
    _is_external_device,
    _sysfs_has_bit,
    discover_keyboards,
    resolve_keyboard_device,
    resolve_mouse_device,
    validate_device_path,
)
from btplay.input_reader import KbmController, KeyboardController
from btplay.onboarding import run_init_wizard


class _FakePipeDevice:
    def __init__(self, events):
        self.r_fd, self.w_fd = os.pipe()
        self._events = list(events)
        self.grabbed = False
        self.closed = False

    def fileno(self):
        return self.r_fd

    @property
    def fd(self):
        return self.r_fd

    def signal_ready(self):
        os.write(self.w_fd, b"\x01")

    def grab(self):
        self.grabbed = True

    def ungrab(self):
        self.grabbed = False

    def read(self):
        os.read(self.r_fd, 64)
        batch = list(self._events)
        self._events.clear()
        return batch

    def close(self):
        self.closed = True
        for fd in (self.r_fd, self.w_fd):
            try:
                os.close(fd)
            except OSError:
                pass


def _ev(ev_type, code, value):
    return types.SimpleNamespace(type=ev_type, code=code, value=value)


class TestDevicesAndOnboarding(unittest.TestCase):
    def test_validate_device_path_rejects_outside_dev_input(self):
        with self.assertRaises(ValueError):
            validate_device_path("/etc/passwd")

    def test_discover_keyboards_reports_permission_denied(self):
        with patch("btplay.devices.glob.glob", return_value=["/dev/input/event0"]):
            with patch("btplay.devices.InputDevice", side_effect=PermissionError("denied")):
                with patch("btplay.devices._inspect_sysfs_device", return_value=None):
                    kbs, perm_denied = discover_keyboards()
                    self.assertEqual(kbs, [])
                    self.assertTrue(perm_denied)

    def test_sysfs_bitmask_parsing_and_fallback(self):
        self.assertTrue(_sysfs_has_bit("10000 0000000000000001", 0))
        self.assertFalse(_sysfs_has_bit("1", 5))
        with patch("btplay.devices.glob.glob", return_value=["/dev/input/event6"]):
            with patch("btplay.devices.InputDevice", side_effect=PermissionError("denied")):
                with patch(
                    "btplay.devices._inspect_sysfs_device",
                    return_value=("USB Keyboard", 0x03, True, False),
                ):
                    with patch("btplay.devices._by_id_map", return_value={}):
                        kbs, perm_denied = discover_keyboards()
                        self.assertFalse(perm_denied)
                        self.assertEqual(len(kbs), 1)
                        self.assertEqual(kbs[0].name, "USB Keyboard")
                        self.assertTrue(kbs[0].is_external)

    def test_touchpad_never_classified_as_external(self):
        self.assertFalse(_is_external_device("ELAN1200:00 Touchpad", 0x03))
        self.assertFalse(_is_external_device("AT Translated Set 2 keyboard", 0x11))
        self.assertTrue(_is_external_device("USB Optical Mouse", 0x03))

    def test_resolve_keyboard_and_mouse_prefer_external_usb(self):
        fake_kbs = [
            KeyboardInfo(
                path="/dev/input/event6",
                by_id="/dev/input/by-id/usb-External-kbd",
                name="External USB Keyboard",
                bus_type="USB",
                is_external=True,
            ),
            KeyboardInfo(
                path="/dev/input/event3",
                by_id="",
                name="AT Translated Set 2 keyboard",
                bus_type="Built-in",
                is_external=False,
            ),
        ]
        fake_mice = [
            KeyboardInfo(
                path="/dev/input/event5",
                by_id="/dev/input/by-id/usb-External-mouse",
                name="USB Optical Mouse",
                bus_type="USB",
                is_external=True,
                kind="mouse",
            ),
            KeyboardInfo(
                path="/dev/input/event7",
                by_id="",
                name="ELAN Touchpad",
                bus_type="Built-in",
                is_external=False,
                kind="mouse",
            ),
        ]
        mock_dev = MagicMock()
        with patch("btplay.devices._discover_by_kind", return_value=(fake_kbs, False)):
            with patch("btplay.devices.validate_device_path", side_effect=lambda p: p):
                with patch("btplay.devices.InputDevice", return_value=mock_dev) as ctor:
                    dev = resolve_keyboard_device({})
                    self.assertIs(dev, mock_dev)
                    ctor.assert_called_once_with("/dev/input/event6")

        with patch("btplay.devices._discover_by_kind", return_value=(fake_mice, False)):
            with patch("btplay.devices.validate_device_path", side_effect=lambda p: p):
                with patch("btplay.devices.InputDevice", return_value=mock_dev) as ctor:
                    dev = resolve_mouse_device({})
                    self.assertIs(dev, mock_dev)
                    ctor.assert_called_once_with("/dev/input/event5")

    def test_kbm_controller_forwards_keys_and_chunks_mouse_deltas(self):
        kbd = _FakePipeDevice([
            _ev(ecodes.EV_KEY, ecodes.KEY_LEFTSHIFT, 1),
            _ev(ecodes.EV_KEY, ecodes.KEY_W, 1),
        ])
        mouse = _FakePipeDevice([
            _ev(ecodes.EV_KEY, ecodes.BTN_LEFT, 1),
            _ev(ecodes.EV_REL, ecodes.REL_X, 150),
            _ev(ecodes.EV_REL, ecodes.REL_Y, -20),
            _ev(ecodes.EV_REL, ecodes.REL_WHEEL, 1),
            _ev(ecodes.EV_SYN, ecodes.SYN_REPORT, 0),
        ])
        ctrl = KbmController(kbd, mouse_device=mouse, grab=True)
        packets = []

        def on_packet(_state, pkt):
            packets.append(pkt)
            if len(packets) >= 3:
                ctrl.stop()
            return True

        kbd.signal_ready()
        mouse.signal_ready()
        ctrl.run(on_packet)

        self.assertEqual(len(packets), 3)
        self.assertIn(bytes([0xA1, 0x01, 0x02, 0x00, 0x1A, 0, 0, 0, 0, 0]), packets)
        mouse_packets = [p for p in packets if p[1] == 0x02]
        self.assertEqual(len(mouse_packets), 2)
        self.assertEqual(mouse_packets[0], bytes([0xA1, 0x02, 0x01, 127, 236, 1]))
        self.assertEqual(mouse_packets[1], bytes([0xA1, 0x02, 0x01, 23, 0, 0]))
        self.assertTrue(kbd.closed)
        self.assertTrue(mouse.closed)

    def test_gamepad_coalesces_simultaneous_keys_in_single_syn_frame(self):
        kbd = _FakePipeDevice([
            _ev(ecodes.EV_KEY, ecodes.KEY_W, 1),
            _ev(ecodes.EV_KEY, ecodes.KEY_SPACE, 1),
            _ev(ecodes.EV_SYN, ecodes.SYN_REPORT, 0),
        ])
        ctrl = KeyboardController(kbd, {ecodes.KEY_W: "LS_UP", ecodes.KEY_SPACE: "R2"}, grab=False)
        emitted = []

        def on_state(state, pkt, _actions):
            emitted.append((state.ly, state.r2_axis, pkt))
            ctrl.stop()

        kbd.signal_ready()
        ctrl.run(on_state)
        self.assertEqual(len(emitted), 1)
        self.assertEqual(emitted[0][0], 0)
        self.assertEqual(emitted[0][1], 255)

    def test_mouse_motion_coalesces_without_dropping_counts(self):
        kbd = _FakePipeDevice([])
        mouse = _FakePipeDevice([
            _ev(ecodes.EV_REL, ecodes.REL_X, 5),
            _ev(ecodes.EV_REL, ecodes.REL_Y, -3),
            _ev(ecodes.EV_SYN, ecodes.SYN_REPORT, 0),
            _ev(ecodes.EV_REL, ecodes.REL_X, 7),
            _ev(ecodes.EV_REL, ecodes.REL_Y, -2),
            _ev(ecodes.EV_SYN, ecodes.SYN_REPORT, 0),
        ])
        ctrl = KbmController(kbd, mouse_device=mouse, grab=False, mouse_interval=0.01)
        mouse_packets = []

        def on_packet(_state, pkt):
            if pkt[1] == 0x02:
                mouse_packets.append(pkt)
                ctrl.stop()
            return True

        mouse.signal_ready()
        ctrl.run(on_packet)
        self.assertEqual(len(mouse_packets), 1)
        self.assertEqual(mouse_packets[0], bytes([0xA1, 0x02, 0x00, 12, 251, 0]))

    def test_pause_and_right_ctrl_esc_release_controllers(self):
        kbd = _FakePipeDevice([
            _ev(ecodes.EV_KEY, ecodes.KEY_PAUSE, 1),
            _ev(ecodes.EV_SYN, ecodes.SYN_REPORT, 0),
        ])
        gp_ctrl = KeyboardController(kbd, {ecodes.KEY_W: "LS_UP"}, grab=True)
        kbd.signal_ready()
        gp_ctrl.run(lambda *_args: None)
        self.assertTrue(kbd.closed)
        self.assertFalse(kbd.grabbed)

        kbm_kbd = _FakePipeDevice([
            _ev(ecodes.EV_KEY, ecodes.KEY_RIGHTCTRL, 1),
            _ev(ecodes.EV_KEY, ecodes.KEY_ESC, 1),
            _ev(ecodes.EV_SYN, ecodes.SYN_REPORT, 0),
        ])
        kbm_ctrl = KbmController(kbm_kbd, mouse_device=None, grab=True)
        kbm_kbd.signal_ready()
        kbm_ctrl.run(lambda *_args: True)
        self.assertTrue(kbm_kbd.closed)
        self.assertFalse(kbm_kbd.grabbed)

    def test_init_wizard_saves_minecraft_keyboard_and_mouse(self):
        fake_kbs = [
            KeyboardInfo(
                path="/dev/input/event6",
                by_id="/dev/input/by-id/usb-Keychron-kbd",
                name="Keychron Keyboard",
                bus_type="USB",
                is_external=True,
            )
        ]
        fake_mice = [
            KeyboardInfo(
                path="/dev/input/event5",
                by_id="/dev/input/by-id/usb-Logitech-mouse",
                name="Logitech USB Mouse",
                bus_type="USB",
                is_external=True,
                kind="mouse",
            )
        ]
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmpdir}, clear=False):
                with patch("btplay.config.os.geteuid", return_value=1000):
                    with patch("btplay.onboarding.os.geteuid", return_value=1000):
                        with patch("btplay.onboarding.missing_dependencies", return_value=[]):
                            with patch("btplay.onboarding.discover_keyboards", return_value=(fake_kbs, False)):
                                with patch("btplay.onboarding.discover_mice", return_value=(fake_mice, False)):
                                    with patch("btplay.onboarding.is_gamepad_bluez_configured", return_value=True):
                                        with patch("builtins.input", side_effect=["4", "1", "1"]):
                                            out = io.StringIO()
                                            with redirect_stdout(out):
                                                saved = run_init_wizard()
                    self.assertIn("Detected mice:", out.getvalue())
                    self.assertEqual(saved["preset"], "minecraft")
                    self.assertEqual(saved["device_name"], "Minecraft BTPlay")
                    self.assertEqual(saved["device_by_id"], "/dev/input/by-id/usb-Keychron-kbd")
                    self.assertEqual(saved["mouse_by_id"], "/dev/input/by-id/usb-Logitech-mouse")
                    self.assertTrue(config.config_exists())


if __name__ == "__main__":
    unittest.main()
