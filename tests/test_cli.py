import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from unittest.mock import patch
from btplay.cli import main
from btplay.config import load_config
from btplay.devices import KeyboardInfo


class TestCli(unittest.TestCase):
    def test_help_and_version(self):
        buf = io.StringIO()
        with redirect_stdout(buf):
            code = main([])
        self.assertEqual(code, 0)
        self.assertIn("btplay", buf.getvalue())

        with self.assertRaises(SystemExit) as ctx:
            with redirect_stdout(io.StringIO()):
                main(["--version"])
        self.assertEqual(ctx.exception.code, 0)

    def test_presets_list_show_export_import_use(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            export_path = os.path.join(tmpdir, "exported.json")
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmpdir}, clear=False):
                with patch("btplay.config.os.geteuid", return_value=1000):
                    out = io.StringIO()
                    with redirect_stdout(out):
                        self.assertEqual(main(["presets", "list"]), 0)
                    self.assertIn("default", out.getvalue())
                    self.assertIn("efootball", out.getvalue())
                    self.assertIn("minecraft", out.getvalue())

                    out = io.StringIO()
                    with redirect_stdout(out):
                        self.assertEqual(main(["presets", "show", "minecraft"]), 0)
                    self.assertIn("Keyboard + Mouse Passthrough", out.getvalue())

                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(main(["presets", "use", "minecraft"]), 0)
                    self.assertEqual(load_config()["device_name"], "Minecraft BTPlay")

                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(main(["presets", "export", "efootball", export_path]), 0)
                    with open(export_path, "r", encoding="utf-8") as handle:
                        exported = json.load(handle)
                    self.assertIn("bindings", exported)

                    with redirect_stdout(io.StringIO()):
                        self.assertEqual(main(["presets", "import", "my_profile", export_path]), 0)
                        self.assertEqual(main(["presets", "use", "my_profile"]), 0)

                    out = io.StringIO()
                    with redirect_stdout(out):
                        self.assertEqual(main(["presets", "list"]), 0)
                    self.assertIn("* my_profile", out.getvalue())

    def test_start_requires_root(self):
        err = io.StringIO()
        with patch("btplay.cli.ensure_dependencies", return_value=False):
            with patch("btplay.cli.os.geteuid", return_value=1000):
                with redirect_stderr(err):
                    code = main(["start"])
        self.assertEqual(code, 1)
        self.assertIn("sudo btplay start", err.getvalue())

    def test_devices_listing_with_mocked_discovery(self):
        fake_kbs = [
            KeyboardInfo(
                path="/dev/input/event6",
                by_id="/dev/input/by-id/usb-Demo_Keyboard-event-kbd",
                name="Demo USB Keyboard",
                bus_type="USB",
                is_external=True,
                kind="keyboard",
            )
        ]
        fake_mice = [
            KeyboardInfo(
                path="/dev/input/event5",
                by_id="/dev/input/by-id/usb-Demo_Mouse-event-mouse",
                name="Demo USB Mouse",
                bus_type="USB",
                is_external=True,
                kind="mouse",
            )
        ]
        out = io.StringIO()
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch.dict(os.environ, {"XDG_CONFIG_HOME": tmpdir}, clear=False):
                with patch("btplay.devices.discover_keyboards", return_value=(fake_kbs, False)):
                    with patch("btplay.devices.discover_mice", return_value=(fake_mice, False)):
                        with redirect_stdout(out):
                            code = main(["devices"])
        self.assertEqual(code, 0)
        self.assertIn("Demo USB Keyboard", out.getvalue())
        self.assertIn("Demo USB Mouse", out.getvalue())

    def test_doctor_and_bluez_status(self):
        out = io.StringIO()
        with redirect_stdout(out):
            code = main(["bluez", "status"])
        self.assertEqual(code, 0)
        self.assertIn("BlueZ service", out.getvalue())

        doc_out = io.StringIO()
        with redirect_stdout(doc_out):
            code = main(["doctor"])
        self.assertEqual(code, 0)
        self.assertIn("HID descriptor & report self-test passed", doc_out.getvalue())


if __name__ == "__main__":
    unittest.main()
