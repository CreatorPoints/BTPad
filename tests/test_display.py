import io
import unittest
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch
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
            audio=True,
            control=True,
            max_fps=60,
            bit_rate="3M",
            serial="192.168.1.25:5555",
            max_size=1024,
            video_codec="h265",
            audio_buffer=60,
            video_buffer=30,
            audio_bit_rate="64K",
        )
        self.assertEqual(
            custom_cmd,
            [
                "/usr/local/bin/scrcpy",
                "--stay-awake",
                "--window-title",
                "BTPlay Display",
                "-s",
                "192.168.1.25:5555",
                "--fullscreen",
                "--max-size",
                "1024",
                "--max-fps",
                "60",
                "--video-bit-rate",
                "3M",
                "--video-codec",
                "h265",
                "--video-buffer",
                "30",
                "--audio-buffer",
                "60",
                "--audio-bit-rate",
                "64K",
            ],
        )

    def test_rejects_invalid_inputs(self):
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
        with self.assertRaises(ValueError):
            display.validate_host_port("192.168.1.1;rm")

    def test_detect_wifi_band_and_tuning_profiles(self):
        with patch("btplay.display.shutil.which", return_value="/usr/bin/nmcli"):
            with patch("btplay.display.subprocess.run") as mock_run:
                mock_run.return_value.stdout = "yes:2462 MHz\n"
                self.assertEqual(display.detect_wifi_band(), "2.4ghz")
                key_24, spec_24 = display.resolve_tuning_profile("auto", transport="wifi")
                self.assertEqual(key_24, "wifi_24ghz")
                self.assertEqual(spec_24["bit_rate"], "3M")
                self.assertEqual(spec_24["video_codec"], "h265")

                mock_run.return_value.stdout = "yes:5180 MHz\n"
                self.assertEqual(display.detect_wifi_band(), "5ghz")
                key_5, spec_5 = display.resolve_tuning_profile("auto", transport="wifi")
                self.assertEqual(key_5, "wifi_5ghz")
                self.assertEqual(spec_5["bit_rate"], "8M")

    def test_check_adb_device_usb_and_wifi_fallback(self):
        with patch("btplay.display.find_adb_binary", return_value="/usr/bin/adb"):
            with patch("btplay.display.list_adb_devices", return_value=(["USB123"], [])):
                ok, detail, transport = display.check_adb_device()
                self.assertTrue(ok)
                self.assertEqual(detail, "USB123")
                self.assertEqual(transport, "usb")

            with patch("btplay.display.list_adb_devices", return_value=([], [])):
                with patch(
                    "btplay.display.connect_wifi_device",
                    return_value=("192.168.1.25:5555", "connected to 192.168.1.25:5555"),
                ):
                    ok, detail, transport = display.check_adb_device(wifi_target="192.168.1.25")
                    self.assertTrue(ok)
                    self.assertEqual(detail, "192.168.1.25:5555")
                    self.assertEqual(transport, "wifi")

                with patch("btplay.display.discover_mdns_targets", return_value=["192.168.1.30:41234"]):
                    with patch(
                        "btplay.display.connect_wifi_device",
                        return_value=("192.168.1.30:41234", "connected"),
                    ):
                        ok, detail, transport = display.check_adb_device()
                        self.assertTrue(ok)
                        self.assertEqual(detail, "192.168.1.30:41234")
                        self.assertEqual(transport, "wifi")

    def test_pair_wifi_device_pipes_code_via_stdin(self):
        fake_res = MagicMock(returncode=0, stdout="Successfully paired to 192.168.1.25:37123", stderr="")
        with patch("btplay.display._run_adb", return_value=fake_res) as mock_adb:
            with patch("btplay.display.discover_mdns_targets", return_value=["192.168.1.25:42000"]):
                with patch(
                    "btplay.display.connect_wifi_device",
                    return_value=("192.168.1.25:42000", "connected"),
                ):
                    msg, connected = display.pair_wifi_device("192.168.1.25:37123", "123456")
        self.assertIn("Successfully paired", msg)
        self.assertEqual(connected, "192.168.1.25:42000")
        mock_adb.assert_called_once_with(["pair", "192.168.1.25:37123"], timeout=15, input_text="123456\n")

    def test_cli_display_command_invokes_mirror(self):
        with patch("btplay.cli.DisplayMirror") as mock_cls:
            instance = mock_cls.return_value
            instance.wait.return_value = 0
            with redirect_stdout(io.StringIO()):
                code = main(
                    [
                        "display",
                        "--fullscreen",
                        "--max-fps",
                        "60",
                        "--max-size",
                        "1280",
                        "--video-codec",
                        "h264",
                        "--wifi",
                        "192.168.1.25:5555",
                        "--tuning",
                        "wifi_5ghz",
                    ]
                )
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
                wifi_target="192.168.1.25:5555",
                tuning="wifi_5ghz",
                on_log=print,
            )
            instance.start.assert_called_once()
            instance.wait.assert_called_once()
            instance.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
