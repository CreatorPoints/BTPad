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
                "--video-buffer",
                "0",
                "--audio-buffer",
                "25",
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
            max_size=1280,
            video_codec="h264",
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
                "--max-size",
                "1280",
                "--max-fps",
                "60",
                "--video-bit-rate",
                "16M",
                "--video-codec",
                "h264",
                "--video-buffer",
                "0",
                "--no-audio",
            ],
        )

    def test_rejects_invalid_serial_bitrate_codec_and_size(self):
        with self.assertRaises(ValueError):
            display.build_scrcpy_command("/usr/local/bin/scrcpy", serial="bad;serial")
        with self.assertRaises(ValueError):
            display.build_scrcpy_command("/usr/local/bin/scrcpy", bit_rate="16M;rm")
        with self.assertRaises(ValueError):
            display.build_scrcpy_command("/usr/local/bin/scrcpy", max_fps=0)
        with self.assertRaises(ValueError):
            display.build_scrcpy_command("/usr/local/bin/scrcpy", max_size=0)
        with self.assertRaises(ValueError):
            display.build_scrcpy_command("/usr/local/bin/scrcpy", video_codec="invalid")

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
                code = main(["display", "--fullscreen", "--max-fps", "60", "--max-size", "1280", "--video-codec", "h264"])
            self.assertEqual(code, 0)
            mock_cls.assert_called_once_with(
                screen_off=True,
                fullscreen=True,
                audio=True,
                control=False,
                max_fps=60,
                bit_rate=None,
                serial=None,
                max_size=1280,
                video_codec="h264",
                on_log=print,
            )
            instance.start.assert_called_once()
            instance.wait.assert_called_once()
            instance.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
