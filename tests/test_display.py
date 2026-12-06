import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from btplay import display
from btplay.cli import main


class TestDisplayMirror(unittest.TestCase):
    def test_build_scrcpy_command_defaults_and_options(self):
        cmd = display.build_scrcpy_command(
            "/usr/local/bin/scrcpy",
            version=(5, 0),
        )
        self.assertEqual(
            cmd,
            [
                "/usr/local/bin/scrcpy",
                "--stay-awake",
                "--window-title",
                "BTPlay Display",
                "--turn-screen-off",
                "--no-control",
            ],
        )

        custom_cmd = display.build_scrcpy_command(
            "/usr/local/bin/scrcpy",
            version=(5, 0),
            screen_off=False,
            fullscreen=True,
            audio=False,
            control=True,
            max_fps=60,
            bit_rate="16M",
            serial="R58R12345AB",
        )
        self.assertEqual(
            custom_cmd,
            [
                "/usr/local/bin/scrcpy",
                "--stay-awake",
                "--window-title",
                "BTPlay Display",
                "-s",
                "R58R12345AB",
                "--fullscreen",
                "--max-fps",
                "60",
                "--video-bit-rate",
                "16M",
                "--no-audio",
            ],
        )

    def test_rejects_invalid_serial_and_bitrate(self):
        with self.assertRaises(ValueError):
            display.build_scrcpy_command("/usr/local/bin/scrcpy", serial="bad;serial")
        with self.assertRaises(ValueError):
            display.build_scrcpy_command("/usr/local/bin/scrcpy", bit_rate="16M;rm")
        with self.assertRaises(ValueError):
            display.build_scrcpy_command("/usr/local/bin/scrcpy", max_fps=0)

    def test_check_adb_usb_device_states(self):
        with patch("btplay.display.find_adb_binary", return_value="/usr/bin/adb"):
            with patch("btplay.display.subprocess.run") as mock_run:
                mock_run.return_value.stdout = "List of devices attached\nABC123\tdevice\n"
                ok, detail = display.check_adb_usb_device()
                self.assertTrue(ok)
                self.assertEqual(detail, "ABC123")

                mock_run.return_value.stdout = "List of devices attached\nABC123\tunauthorized\n"
                ok, detail = display.check_adb_usb_device()
                self.assertFalse(ok)
                self.assertIn("unauthorized", detail)

                mock_run.return_value.stdout = "List of devices attached\n\n"
                ok, detail = display.check_adb_usb_device()
                self.assertFalse(ok)
                self.assertIn("USB Debugging", detail)

    def test_cli_display_command_invokes_mirror(self):
        with patch("btplay.cli.DisplayMirror") as mock_cls:
            instance = mock_cls.return_value
            instance.wait.return_value = 0
            with redirect_stdout(io.StringIO()):
                code = main(["display", "--fullscreen", "--max-fps", "60"])
            self.assertEqual(code, 0)
            mock_cls.assert_called_once_with(
                screen_off=True,
                fullscreen=True,
                audio=True,
                control=False,
                max_fps=60,
                bit_rate=None,
                serial=None,
                on_log=print,
            )
            instance.start.assert_called_once()
            instance.wait.assert_called_once()
            instance.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
