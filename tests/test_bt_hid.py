import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from btplay import bt_hid
from btplay.cli import main


class TestBtHid(unittest.TestCase):
    def test_adapter_class_reenforced_when_bluez_resets_it(self):
        server = bt_hid.BluetoothGamepadServer(device_name="Default BTPlay", mode="gamepad")
        server._adapter_name = "hci0"
        with patch("btplay.bt_hid._set_adapter_class") as mock_set_cls:
            server._on_adapter_props_changed("org.bluez.Adapter1", {"Class": 0x7C010C}, [])
            mock_set_cls.assert_called_once_with("hci0", bt_hid.GAMEPAD_CLASS)

        kbm_server = bt_hid.BluetoothGamepadServer(device_name="Minecraft BTPlay", mode="kbm")
        kbm_server._adapter_name = "hci0"
        with patch("btplay.bt_hid._set_adapter_class") as mock_set_cls:
            kbm_server._on_adapter_props_changed("org.bluez.Adapter1", {"Class": 0x7C010C}, [])
            mock_set_cls.assert_called_once_with("hci0", bt_hid.KBM_CLASS)

    def test_bluez_forget_cli_removes_devices(self):
        out = io.StringIO()
        with patch("btplay.cli.os.geteuid", return_value=0):
            with patch("btplay.bt_hid.remove_bonded_devices", return_value=["Phone (11:22:33:44:55:66)"]):
                with redirect_stdout(out):
                    code = main(["bluez", "forget"])
        self.assertEqual(code, 0)
        self.assertIn("Removed Bluetooth pairings", out.getvalue())


if __name__ == "__main__":
    unittest.main()
