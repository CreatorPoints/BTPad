import unittest
from unittest.mock import patch
from btplay import gui
from btplay.cli import main


class TestGuiHelpers(unittest.TestCase):
    def test_build_start_command_bluetooth_standby(self):
        with patch("btplay.gui._cli_executable", return_value=["/usr/local/bin/btplay"]):
            cmd = gui._build_start_command(
                preset="kbm",
                keyboard="/dev/input/event6",
                mouse="/dev/input/event5",
                grab=True,
                auto_setup=True,
                standby=True,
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
                    "--standby",
                    "--auto-setup",
                ],
            )

    def test_build_display_command_screen_off_and_on(self):
        with patch("btplay.gui._cli_executable", return_value=["/usr/local/bin/btplay"]):
            cmd_screen_on = gui._build_display_command(
                display_screen_off=False,
                display_audio=True,
                display_fullscreen=True,
                display_max_fps=0,
                display_bit_rate="12M",
                display_max_size=0,
                display_video_codec="h265",
            )
            self.assertEqual(
                cmd_screen_on,
                [
                    "/usr/local/bin/btplay",
                    "display",
                    "--control",
                    "--keep-screen-on",
                    "--fullscreen",
                    "--bit-rate",
                    "12M",
                    "--video-codec",
                    "h265",
                ],
            )

            cmd_screen_off = gui._build_display_command(
                display_screen_off=True,
                display_audio=False,
                display_max_fps=60,
                display_bit_rate="8M",
                display_max_size=1280,
                display_video_codec="h264",
                display_serial="XYZ123",
            )
            self.assertEqual(
                cmd_screen_off,
                [
                    "/usr/local/bin/btplay",
                    "display",
                    "--no-audio",
                    "--max-fps",
                    "60",
                    "--bit-rate",
                    "8M",
                    "--max-size",
                    "1280",
                    "--video-codec",
                    "h264",
                    "--serial",
                    "XYZ123",
                ],
            )

    def test_wrap_privileged_uses_pkexec_for_non_root(self):
        with patch("btplay.gui.os.geteuid", return_value=1000):
            with patch("btplay.gui.shutil.which", return_value="/usr/bin/pkexec"):
                wrapped = gui._wrap_privileged(["/usr/local/bin/btplay", "_worker"])
                self.assertEqual(wrapped, ["/usr/bin/pkexec", "/usr/local/bin/btplay", "_worker"])

    def test_cli_gui_dispatches_launch_gui(self):
        with patch("btplay.gui.launch_gui", return_value=0) as mock_launch:
            code = main(["gui"])
            self.assertEqual(code, 0)
            mock_launch.assert_called_once()

    def test_worker_requires_root(self):
        with patch("btplay.cli.os.geteuid", return_value=1000):
            code = main(["_worker"])
            self.assertEqual(code, 1)

    def test_app_activate_calls_show_all_and_present(self):
        app = gui.BTPlayApplication()
        fake_win = unittest.mock.MagicMock()
        with patch("btplay.gui.BTPlayWindow", return_value=fake_win):
            app.do_activate()
        fake_win.show_all.assert_called_once()
        fake_win.present.assert_called_once()


if __name__ == "__main__":
    unittest.main()
