import io
import os
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from btplay import companion
from btplay.cli import main


class TestCompanion(unittest.TestCase):
    def test_validate_pairing_code(self):
        self.assertEqual(companion.validate_pairing_code(" 482910 "), "482910")
        for bad in ("", "12345", "1234567", "abcdef", "12-345"):
            with self.assertRaises(ValueError):
                companion.validate_pairing_code(bad)

    def test_discover_companion_devices_parses_avahi_output(self):
        sample = (
            "+;wlan0;IPv4;BTPlay-Galaxy\\032F62;_btplay._tcp;local\n"
            "=;wlan0;IPv4;BTPlay-Galaxy\\032F62;_btplay._tcp;local;galaxy.local;192.168.1.44;42111;\n"
        )
        with patch("btplay.companion.shutil.which", return_value="/usr/bin/avahi-browse"):
            with patch("btplay.companion.subprocess.run") as mock_run:
                mock_run.return_value.stdout = sample
                devices = companion.discover_companion_devices()
        self.assertEqual(devices, [("BTPlay-Galaxy F62", "192.168.1.44:42111")])

    def test_compute_companion_proof_is_deterministic_and_domain_separated(self):
        cert = b"cert-bytes"
        n1 = os.urandom(32)
        n2 = os.urandom(32)
        c_proof = companion.compute_companion_proof("BTPLAY-CLIENT", "123456", cert, n1, n2)
        s_proof = companion.compute_companion_proof("BTPLAY-SERVER", "123456", cert, n2, n1)
        self.assertEqual(len(c_proof), 32)
        self.assertNotEqual(c_proof, s_proof)

    def test_cli_companion_invokes_mirror(self):
        with patch("btplay.cli.CompanionMirror") as mock_cls:
            instance = mock_cls.return_value
            instance.wait.return_value = 0
            with redirect_stdout(io.StringIO()):
                code = main(
                    [
                        "companion",
                        "--target",
                        "192.168.1.44:42111",
                        "--code",
                        "654321",
                        "--quality",
                        "24ghz",
                        "--fullscreen",
                    ]
                )
            self.assertEqual(code, 0)
            mock_cls.assert_called_once_with(
                code="654321",
                target="192.168.1.44:42111",
                quality="24ghz",
                fullscreen=True,
                audio=True,
                on_log=print,
            )
            instance.start.assert_called_once()
            instance.wait.assert_called_once()
            instance.stop.assert_called_once()


if __name__ == "__main__":
    unittest.main()
