import unittest
from unittest.mock import patch
from btplay import gui
from btplay.cli import main


class TestGuiHelpers(unittest.TestCase):
    def test_build_start_command_with_display_and_devices(self):
        with patch("btplay.gui._resolve_cli_exec", return_value=["/usr/local/bin/btplay"]):
            cmd = gui._build_start_command(
                preset="kbm",
                kbd_path="/dev/input/event6",
                mouse_path="/dev/input/event5",
                grab=True,
                auto_setup=True,
                display_enabled=True,
                screen_off=True,
                audio=True,
                fullscreen=False,
                max_fps="60",
                bit_rate="16M",
                serial="XYZ123",
                max_size="1280",
                video_codec="h264",
                wifi_target="192.168.1.25:5555",
                tuning="wifi_24ghz",
            )
            self.assertEqual(
                cmd,
                [
                    "/usr/local/bin/btplay",
                    "start",
                    "--preset",
                    "kbm",
                    "--stdin-stop",
                    "--device",
                    "/dev/input/event6",
                    "--mouse",
                    "/dev/input/event5",
                    "--auto-setup",
                    "--display",
                    "--max-fps",
                    "60",
                    "--bit-rate",
                    "16M",
                    "--max-size",
                    "1280",
                    "--video-codec",
                    "h264",
                    "--wifi",
                    "192.168.1.25:5555",
                    "--tuning",
                    "wifi_24ghz",
                    "--serial",
                    "XYZ123",
                ],
            )

    def test_build_start_command_companion_mode(self):
        with patch("btplay.gui._resolve_cli_exec", return_value=["/usr/local/bin/btplay"]):
            cmd = gui._build_start_command(
                preset="minecraft",
                kbd_path="/dev/input/event6",
                mouse_path="/dev/input/event5",
                grab=True,
                auto_setup=True,
                display_enabled=True,
                screen_off=True,
                audio=True,
                fullscreen=True,
                max_fps="",
                bit_rate="",
                serial="",
                display_source="companion",
                companion_code="482910",
                companion_target="192.168.1.44:42111",
                tuning="wifi_24ghz",
            )
            self.assertEqual(
                cmd,
                [
                    "/usr/local/bin/btplay",
                    "start",
                    "--preset",
                    "minecraft",
                    "--stdin-stop",
                    "--device",
                    "/dev/input/event6",
                    "--mouse",
                    "/dev/input/event5",
                    "--auto-setup",
                    "--companion",
                    "--code",
                    "482910",
                    "--target",
                    "192.168.1.44:42111",
                    "--fullscreen",
                    "--tuning",
                    "wifi_24ghz",
                ],
            )

    def test_wrap_privileged_uses_pkexec_for_non_root(self):
        with patch("btplay.gui.os.geteuid", return_value=1000):
            with patch("btplay.gui.shutil.which", return_value="/usr/bin/pkexec"):
                wrapped = gui._wrap_privileged(["/usr/local/bin/btplay", "start"])
                self.assertEqual(wrapped, ["/usr/bin/pkexec", "/usr/local/bin/btplay", "start"])

    def test_cli_gui_dispatches_launch_gui(self):
        with patch("btplay.gui.launch_gui", return_value=0) as mock_launch:
            code = main(["gui"])
            self.assertEqual(code, 0)
            mock_launch.assert_called_once()

    def test_app_activate_calls_show_all_and_present(self):
        app = gui.BTPlayApplication()
        fake_win = unittest.mock.MagicMock()
        with patch.object(app, "get_active_window", return_value=None):
            with patch("btplay.gui.BTPlayWindow", return_value=fake_win):
                app.do_activate()
        fake_win.show_all.assert_called_once()
        fake_win.present.assert_called_once()


if __name__ == "__main__":
    unittest.main()
