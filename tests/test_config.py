import os
import stat
import tempfile
import unittest
from unittest.mock import patch
from btplay import config
from btplay.presets import default_bt_name


class TestConfigAndPresets(unittest.TestCase):
    def test_profile_name_validation_blocks_traversal(self):
        self.assertEqual(config.validate_profile_name("my_pad-1"), "my_pad-1")
        for bad_name in ("", "../evil", "a/b", ".hidden", "x" * 49, "bad name"):
            with self.assertRaises(ValueError):
                config.validate_profile_name(bad_name)

    def test_default_bt_naming_convention(self):
        self.assertEqual(default_bt_name("default"), "Default BTPlay")
        self.assertEqual(default_bt_name("kbm"), "KBM BTPlay")
        self.assertEqual(default_bt_name("efootball"), "eFootball BTPlay")
        self.assertEqual(default_bt_name("minecraft"), "Minecraft BTPlay")
        self.assertEqual(default_bt_name("custom_kbm"), "Custom Kbm BTPlay")

    def test_resolve_desktop_user_prefers_pkexec_uid(self):
        fake_pw = type("FakePw", (), {"pw_dir": "/home/alice", "pw_uid": 1001, "pw_gid": 1001})()
        with patch("btplay.config.os.geteuid", return_value=0):
            with patch("btplay.config.os.path.isdir", return_value=True):
                with patch.dict(os.environ, {"PKEXEC_UID": "1001"}, clear=True):
                    with patch("btplay.config.pwd.getpwuid", return_value=fake_pw):
                        pw = config.resolve_desktop_user()
                        self.assertIs(pw, fake_pw)

    def test_save_and_load_config_permissions(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmpdir}, clear=False):
                with patch("btplay.config.os.geteuid", return_value=1000):
                    saved = config.save_config(
                        {
                            "preset": "minecraft",
                            "device_name": "Minecraft BTPlay",
                            "device_by_id": "/dev/input/by-id/test-kbd",
                            "device_name_match": "Test Keyboard",
                            "device_path": "/dev/input/event6",
                            "mouse_by_id": "/dev/input/by-id/test-mouse",
                            "mouse_name_match": "Test Mouse",
                            "mouse_path": "/dev/input/event5",
                            "grab": True,
                        }
                    )
                    self.assertEqual(saved["preset"], "minecraft")
                    loaded = config.load_config()
                    self.assertEqual(loaded, saved)

                    cfg_dir_mode = stat.S_IMODE(os.stat(config.get_config_dir()).st_mode)
                    cfg_file_mode = stat.S_IMODE(os.stat(config.get_config_path()).st_mode)
                    self.assertEqual(cfg_dir_mode, 0o700)
                    self.assertEqual(cfg_file_mode, 0o600)

    def test_resolve_presets_and_custom_profile(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmpdir}, clear=False):
                with patch("btplay.config.os.geteuid", return_value=1000):
                    default_map = config.resolve_keymap("default")
                    efootball_map = config.resolve_keymap("efootball")
                    minecraft_map = config.resolve_keymap("minecraft")
                    self.assertEqual(default_map["preset_name"], "default")
                    self.assertEqual(default_map["default_device_name"], "Default BTPlay")
                    self.assertEqual(efootball_map["preset_name"], "efootball")
                    self.assertEqual(efootball_map["default_device_name"], "eFootball BTPlay")
                    self.assertEqual(efootball_map["bindings"]["KEY_SPACE"], "R2")
                    self.assertEqual(minecraft_map["mode"], "kbm")
                    self.assertEqual(minecraft_map["default_device_name"], "Minecraft BTPlay")
                    self.assertEqual(minecraft_map["bindings"], {})

                    config.save_custom_profile(
                        "custom1",
                        {"KEY_W": "LS_UP", "KEY_J": "A"},
                    )
                    custom_map = config.resolve_keymap("custom1")
                    self.assertEqual(custom_map["preset_name"], "custom1")
                    self.assertEqual(custom_map["default_device_name"], "Custom1 BTPlay")
                    self.assertIn("custom1", config.list_custom_profiles())


if __name__ == "__main__":
    unittest.main()
