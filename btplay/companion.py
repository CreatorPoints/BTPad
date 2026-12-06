import hashlib
import hmac
import os
import re
import shutil
import socket
import struct
import subprocess
import threading
from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from btplay.display import (
    _desktop_user_spawn_kwargs,
    detect_wifi_band,
    validate_host_port,
)

FRAME_VIDEO = 1
FRAME_AUDIO = 2
MAX_FRAME_BYTES = 8 * 1024 * 1024
CODE_RE = re.compile(r"^\d{6}$")
LEN_STRUCT = struct.Struct(">I")
NONCE_STRUCT = struct.Struct(">IQ")


def validate_pairing_code(code):
    cleaned = str(code).strip()
    if not CODE_RE.fullmatch(cleaned):
        raise ValueError("Invalid pairing code. Expected 6 digits.")
    return cleaned


def discover_companion_devices(timeout=2.5):
    avahi_bin = shutil.which("avahi-browse")
    if not avahi_bin:
        return []
    try:
        res = subprocess.run(
            [avahi_bin, "-rt", "_btplay._tcp", "-p"],
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return []

    found = []
    seen = set()
    for line in (res.stdout or "").splitlines():
        if not line.startswith("="):
            continue
        parts = line.split(";")
        if len(parts) < 9:
            continue
        proto = parts[2]
        name = parts[3].replace("\\032", " ")
        ip = parts[7].strip()
        port = parts[8].strip()
        if proto != "IPv4" or not ip or not port.isdigit():
            continue
        target = f"{ip}:{port}"
        if target not in seen:
            seen.add(target)
            found.append((name, target))
    return found


def compute_companion_proof(domain, code, key_a, key_b, nonce_a, nonce_b):
    return hmac.new(
        code.encode("utf-8"),
        domain.encode("ascii") + key_a + key_b + nonce_a + nonce_b,
        hashlib.sha256,
    ).digest()


def _read_line(sock, max_len=2048):
    buf = bytearray()
    while len(buf) < max_len:
        chunk = sock.recv(1)
        if not chunk:
            return None
        if chunk == b"\n":
            return buf.decode("ascii", errors="strict").strip()
        if chunk != b"\r":
            buf.extend(chunk)
    return None


def _recv_exact(sock, size):
    buf = bytearray(size)
    view = memoryview(buf)
    received = 0
    while received < size:
        n = sock.recv_into(view[received:], size - received)
        if n == 0:
            raise EOFError("Companion stream closed")
        received += n
    return bytes(buf)


def _resolve_companion_quality(quality="auto"):
    q = (quality or "auto").lower()
    if q in ("24ghz", "2.4ghz", "wifi_24ghz"):
        return "24ghz"
    if q in ("5ghz", "wifi_5ghz"):
        return "5ghz"
    band = detect_wifi_band()
    return "5ghz" if band == "5ghz" else "24ghz"


def connect_and_authenticate(host_port, code, quality="auto", timeout=8.0):
    target = validate_host_port(host_port)
    if ":" not in target:
        raise ValueError("Target must include port (e.g. 192.168.1.25:42311)")
    host, port_str = target.rsplit(":", 1)
    port = int(port_str)
    clean_code = validate_pairing_code(code)
    profile = _resolve_companion_quality(quality)

    sock = socket.create_connection((host, port), timeout=timeout)
    sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
    sock.settimeout(timeout)

    try:
        hello = _read_line(sock)
        if not hello or not hello.startswith("BTPLAY2 "):
            raise RuntimeError("Unexpected companion protocol greeting (update Android Companion app)")
        hello_parts = hello.split(" ")
        if len(hello_parts) != 3:
            raise RuntimeError("Malformed companion handshake greeting")
        server_pub_der = bytes.fromhex(hello_parts[1])
        server_nonce = bytes.fromhex(hello_parts[2])
        if len(server_nonce) != 32:
            raise RuntimeError("Invalid server nonce length")

        server_pub = serialization.load_der_public_key(server_pub_der)
        client_priv = ec.generate_private_key(ec.SECP256R1())
        client_pub_der = client_priv.public_key().public_bytes(
            serialization.Encoding.DER,
            serialization.PublicFormat.SubjectPublicKeyInfo,
        )
        ecdh_secret = client_priv.exchange(ec.ECDH(), server_pub)

        client_nonce = os.urandom(32)
        client_proof = compute_companion_proof(
            "BTPLAY2-C", clean_code, server_pub_der, client_pub_der, server_nonce, client_nonce
        )
        auth_msg = (
            f"AUTH {client_pub_der.hex()} {client_nonce.hex()} {client_proof.hex()} {profile}\n"
        ).encode("ascii")
        sock.sendall(auth_msg)

        reply = _read_line(sock)
        if not reply or reply.startswith("ERR"):
            raise PermissionError("Invalid 6-digit pairing code rejected by phone")
        parts = reply.split(" ")
        if len(parts) < 3 or parts[0] != "OK":
            raise RuntimeError("Unexpected authentication response from phone")

        server_proof = bytes.fromhex(parts[1])
        expected_server = compute_companion_proof(
            "BTPLAY2-S", clean_code, client_pub_der, server_pub_der, client_nonce, server_nonce
        )
        if not hmac.compare_digest(expected_server, server_proof):
            raise PermissionError("Phone server proof mismatch")

        session_key = hashlib.sha256(
            ecdh_secret + server_nonce + client_nonce + clean_code.encode("utf-8")
        ).digest()
        aesgcm = AESGCM(session_key)
        audio_enabled = parts[2] == "1"
        sock.settimeout(None)
        return sock, aesgcm, audio_enabled, profile
    except Exception:
        sock.close()
        raise


def _find_video_player_cmd(fullscreen=False):
    ffplay_bin = shutil.which("ffplay")
    if not ffplay_bin:
        raise RuntimeError("ffplay is required to display Companion video stream (install ffmpeg)")
    cmd = [
        ffplay_bin,
        "-f",
        "h264",
        "-fflags",
        "nobuffer",
        "-flags",
        "low_delay",
        "-framedrop",
        "-probesize",
        "32",
        "-analyzeduration",
        "0",
        "-window_title",
        "BTPlay Companion",
    ]
    if fullscreen:
        cmd.append("-fs")
    cmd.extend(["-i", "pipe:0"])
    return cmd


def _find_audio_player_cmd():
    pw_cat = shutil.which("pw-cat")
    if pw_cat:
        return [
            pw_cat,
            "--playback",
            "--raw",
            "--rate=48000",
            "--channels=2",
            "--format=s16",
            "-",
        ]
    pacat = shutil.which("pacat")
    if pacat:
        return [
            pacat,
            "--raw",
            "--rate=48000",
            "--channels=2",
            "--format=s16le",
        ]
    aplay = shutil.which("aplay")
    if aplay:
        return [aplay, "-q", "-f", "S16_LE", "-r", "48000", "-c", "2", "-"]
    return None


class CompanionMirror:
    def __init__(
        self,
        code,
        target=None,
        quality="auto",
        fullscreen=False,
        audio=True,
        on_log=None,
    ):
        self.code = validate_pairing_code(code)
        self.target = target
        self.quality = quality
        self.fullscreen = fullscreen
        self.audio = audio
        self.on_log = on_log or print
        self._sock = None
        self._aesgcm = None
        self._video_proc = None
        self._audio_proc = None
        self._stop_event = threading.Event()
        self._thread = None

    def start(self):
        target = self.target
        if not target:
            discovered = discover_companion_devices()
            if not discovered:
                raise RuntimeError(
                    "No BTPlay Companion found on Wi-Fi. Start BTPlay Companion on Android or pass IP:Port."
                )
            name, target = discovered[0]
            self.on_log(f"Discovered companion '{name}' at {target}")

        self._stop_event.clear()
        sock, aesgcm, audio_available, profile = connect_and_authenticate(
            target, self.code, quality=self.quality
        )
        self._sock = sock
        self._aesgcm = aesgcm

        spawn_kwargs = _desktop_user_spawn_kwargs()
        video_cmd = _find_video_player_cmd(fullscreen=self.fullscreen)
        self._video_proc = subprocess.Popen(
            video_cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            **spawn_kwargs,
        )

        if self.audio and audio_available:
            audio_cmd = _find_audio_player_cmd()
            if audio_cmd:
                self._audio_proc = subprocess.Popen(
                    audio_cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    **spawn_kwargs,
                )

        self.on_log(
            f"Companion connected ({target}, profile={profile}, "
            f"audio={'on' if self._audio_proc else 'off'})"
        )
        self._thread = threading.Thread(target=self._pump_loop, daemon=True)
        self._thread.start()
        return self._thread

    def _pump_loop(self):
        expected_seq = 0
        try:
            while not self._stop_event.is_set() and self._sock is not None:
                len_bytes = _recv_exact(self._sock, LEN_STRUCT.size)
                (cipher_len,) = LEN_STRUCT.unpack(len_bytes)
                if cipher_len <= 16 or cipher_len > MAX_FRAME_BYTES:
                    break
                nonce = _recv_exact(self._sock, NONCE_STRUCT.size)
                if nonce != NONCE_STRUCT.pack(0, expected_seq):
                    break
                expected_seq += 1
                ciphertext = _recv_exact(self._sock, cipher_len)
                plain = self._aesgcm.decrypt(nonce, ciphertext, nonce)
                if not plain:
                    continue
                frame_type = plain[0]
                payload = plain[1:]
                if frame_type == FRAME_VIDEO and self._video_proc is not None:
                    try:
                        self._video_proc.stdin.write(payload)
                        self._video_proc.stdin.flush()
                    except (BrokenPipeError, OSError):
                        break
                elif frame_type == FRAME_AUDIO and self._audio_proc is not None:
                    try:
                        self._audio_proc.stdin.write(payload)
                        self._audio_proc.stdin.flush()
                    except (BrokenPipeError, OSError):
                        self._audio_proc = None
        except (EOFError, OSError, InvalidTag):
            pass
        finally:
            self.stop()

    def wait(self):
        if self._thread is not None:
            self._thread.join()
        return 0

    def stop(self):
        self._stop_event.set()
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
            self._sock = None
        for proc in (self._video_proc, self._audio_proc):
            if proc is not None and proc.poll() is None:
                try:
                    if proc.stdin is not None:
                        proc.stdin.close()
                except OSError:
                    pass
                proc.terminate()
                try:
                    proc.wait(timeout=2.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait()
        self._video_proc = None
        self._audio_proc = None
