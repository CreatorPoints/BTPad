import hashlib
import io
import os
import socket
import struct
import threading
import unittest
from contextlib import redirect_stdout
from unittest.mock import patch
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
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

    def test_ecdh_hmac_and_aesgcm_handshake(self):
        code = "482910"
        srv_sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        srv_sock.bind(("127.0.0.1", 0))
        srv_sock.listen(1)
        port = srv_sock.getsockname()[1]

        server_result = {}

        def server_worker():
            conn, _ = srv_sock.accept()
            with conn:
                srv_priv = ec.generate_private_key(ec.SECP256R1())
                srv_pub_der = srv_priv.public_key().public_bytes(
                    serialization.Encoding.DER,
                    serialization.PublicFormat.SubjectPublicKeyInfo,
                )
                srv_nonce = os.urandom(32)
                conn.sendall(f"BTPLAY2 {srv_pub_der.hex()} {srv_nonce.hex()}\n".encode("ascii"))

                line = companion._read_line(conn)
                parts = line.split(" ")
                cli_pub_der = bytes.fromhex(parts[1])
                cli_nonce = bytes.fromhex(parts[2])
                cli_proof = bytes.fromhex(parts[3])

                expected = companion.compute_companion_proof(
                    "BTPLAY2-C", code, srv_pub_der, cli_pub_der, srv_nonce, cli_nonce
                )
                server_result["auth_ok"] = expected == cli_proof
                cli_pub = serialization.load_der_public_key(cli_pub_der)
                secret = srv_priv.exchange(ec.ECDH(), cli_pub)
                key = hashlib.sha256(secret + srv_nonce + cli_nonce + code.encode("utf-8")).digest()

                srv_proof = companion.compute_companion_proof(
                    "BTPLAY2-S", code, cli_pub_der, srv_pub_der, cli_nonce, srv_nonce
                )
                conn.sendall(f"OK {srv_proof.hex()} 1\n".encode("ascii"))

                nonce = struct.pack(">IQ", 0, 0)
                ct = AESGCM(key).encrypt(nonce, b"\x01HELLO_NAL", nonce)
                conn.sendall(struct.pack(">I", len(ct)) + nonce + ct)

        t = threading.Thread(target=server_worker, daemon=True)
        t.start()

        try:
            cli_sock, aesgcm, audio_enabled, _ = companion.connect_and_authenticate(
                f"127.0.0.1:{port}", code, quality="24ghz"
            )
            with cli_sock:
                self.assertTrue(server_result["auth_ok"])
                self.assertTrue(audio_enabled)
                (cipher_len,) = companion.LEN_STRUCT.unpack(companion._recv_exact(cli_sock, 4))
                nonce = companion._recv_exact(cli_sock, 12)
                ct = companion._recv_exact(cli_sock, cipher_len)
                plain = aesgcm.decrypt(nonce, ct, nonce)
                self.assertEqual(plain, b"\x01HELLO_NAL")
        finally:
            t.join(timeout=2)
            srv_sock.close()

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
