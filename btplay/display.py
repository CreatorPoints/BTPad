import os
import re
import shutil
import subprocess
import time
from btplay.config import resolve_desktop_user

VERSION_RE = re.compile(r"scrcpy\s+(\d+)\.(\d+)")
SERIAL_RE = re.compile(r"^[a-zA-Z0-9._:-]{1,96}$")
HOST_PORT_RE = re.compile(r"^[a-zA-Z0-9._-]{1,64}(?::\d{1,5})?$")
PAIR_CODE_RE = re.compile(r"^\d{4,12}$")
VALID_VIDEO_CODECS = ("h264", "h265", "av1", "vp8", "vp9")
VALID_TUNING_PROFILES = ("auto", "usb", "wifi_5ghz", "wifi_24ghz")

TUNING_PRESETS = {
    "usb": {
        "max_size": None,
        "max_fps": None,
        "bit_rate": "16M",
        "video_codec": "h264",
        "video_buffer": 0,
        "audio_buffer": 25,
        "audio_bit_rate": "128K",
    },
    "wifi_5ghz": {
        "max_size": 1600,
        "max_fps": 60,
        "bit_rate": "8M",
        "video_codec": "h264",
        "video_buffer": 15,
        "audio_buffer": 40,
        "audio_bit_rate": "96K",
    },
    "wifi_24ghz": {
        "max_size": 1024,
        "max_fps": 60,
        "bit_rate": "3M",
        "video_codec": "h265",
        "video_buffer": 30,
        "audio_buffer": 60,
        "audio_bit_rate": "64K",
    },
}


def find_scrcpy_binary():
    for candidate in ("/usr/local/bin/scrcpy", shutil.which("scrcpy")):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def find_adb_binary():
    for candidate in ("/usr/local/bin/adb", "/usr/local/lib/scrcpy/adb", shutil.which("adb")):
        if candidate and os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return None


def get_scrcpy_version(scrcpy_bin=None):
    binary = scrcpy_bin or find_scrcpy_binary()
    if not binary:
        return None
    try:
        res = subprocess.run([binary, "--version"], capture_output=True, text=True, check=False)
    except OSError:
        return None
    match = VERSION_RE.search(res.stdout or "")
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)))


def _desktop_user_spawn_kwargs():
    base_path = "/usr/local/bin:/usr/bin:/bin"
    if os.geteuid() != 0:
        env = os.environ.copy()
        env["PATH"] = f"{base_path}:{env.get('PATH', '')}"
        env.setdefault("ADB_MDNS_AUTO_CONNECT", "adb-tls-connect")
        return {"env": env}

    pw = resolve_desktop_user()
    if pw is None or pw.pw_uid == 0:
        env = os.environ.copy()
        env["PATH"] = f"{base_path}:{env.get('PATH', '')}"
        env.setdefault("ADB_MDNS_AUTO_CONNECT", "adb-tls-connect")
        return {"env": env}

    env = os.environ.copy()
    env["HOME"] = pw.pw_dir
    env["USER"] = pw.pw_name
    env["LOGNAME"] = pw.pw_name
    env["PATH"] = base_path
    env.setdefault("ADB_MDNS_AUTO_CONNECT", "adb-tls-connect")

    xdg_runtime = env.get("XDG_RUNTIME_DIR") or f"/run/user/{pw.pw_uid}"
    if os.path.isdir(xdg_runtime):
        env["XDG_RUNTIME_DIR"] = xdg_runtime
        bus_sock = os.path.join(xdg_runtime, "bus")
        if not env.get("DBUS_SESSION_BUS_ADDRESS") and os.path.exists(bus_sock):
            env["DBUS_SESSION_BUS_ADDRESS"] = f"unix:path={bus_sock}"
        if not env.get("WAYLAND_DISPLAY"):
            for sock_name in ("wayland-0", "wayland-1"):
                if os.path.exists(os.path.join(xdg_runtime, sock_name)):
                    env["WAYLAND_DISPLAY"] = sock_name
                    break

    if not env.get("DISPLAY"):
        if os.path.exists("/tmp/.X11-unix/X0"):
            env["DISPLAY"] = ":0"
        elif os.path.isdir("/tmp/.X11-unix"):
            for entry in sorted(os.listdir("/tmp/.X11-unix")):
                if entry.startswith("X") and entry[1:].isdigit():
                    env["DISPLAY"] = f":{entry[1:]}"
                    break

    return {
        "env": env,
        "user": pw.pw_uid,
        "group": pw.pw_gid,
    }


def _run_adb(args, timeout=10, input_text=None):
    binary = find_adb_binary()
    if not binary:
        raise RuntimeError("adb binary not found. Run './install.sh' to install it.")
    return subprocess.run(
        [binary, *args],
        input=input_text,
        capture_output=True,
        text=True,
        timeout=timeout,
        check=False,
        **_desktop_user_spawn_kwargs(),
    )


def _is_network_serial(serial):
    return ":" in serial or "_adb-tls-connect" in serial


def detect_wifi_band():
    if shutil.which("nmcli"):
        try:
            res = subprocess.run(
                ["nmcli", "-t", "-f", "ACTIVE,FREQ", "dev", "wifi"],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            for line in (res.stdout or "").splitlines():
                if line.startswith("yes:"):
                    match = re.search(r"(\d+)", line.split(":", 1)[1])
                    if match:
                        freq_mhz = int(match.group(1))
                        return "5ghz" if freq_mhz >= 4900 else "2.4ghz"
        except (OSError, subprocess.SubprocessError):
            pass

    iwconfig_bin = shutil.which("iwconfig")
    if iwconfig_bin:
        try:
            res = subprocess.run(
                [iwconfig_bin],
                capture_output=True,
                text=True,
                timeout=3,
                check=False,
            )
            match = re.search(r"Frequency:(\d+(?:\.\d+)?)\s*GHz", res.stdout or "")
            if match:
                freq_ghz = float(match.group(1))
                return "5ghz" if freq_ghz >= 4.9 else "2.4ghz"
        except (OSError, subprocess.SubprocessError):
            pass

    return "2.4ghz"


def list_adb_devices(adb_bin=None):
    binary = adb_bin or find_adb_binary()
    if not binary:
        return [], []
    res = subprocess.run(
        [binary, "devices"],
        capture_output=True,
        text=True,
        timeout=8,
        check=False,
        **_desktop_user_spawn_kwargs(),
    )
    authorized = []
    unauthorized = []
    for line in (res.stdout or "").splitlines()[1:]:
        parts = line.strip().split()
        if len(parts) < 2:
            continue
        dev_serial, state = parts[0], parts[1]
        if state == "device":
            authorized.append(dev_serial)
        elif state == "unauthorized":
            unauthorized.append(dev_serial)
    return authorized, unauthorized


def discover_mdns_targets():
    if not find_adb_binary():
        return []
    try:
        res = _run_adb(["mdns", "services"], timeout=5)
    except (RuntimeError, subprocess.SubprocessError):
        return []
    targets = []
    for line in (res.stdout or "").splitlines():
        if "_adb-tls-connect._tcp" not in line:
            continue
        match = re.search(r"([0-9]+\.[0-9]+\.[0-9]+\.[0-9]+:\d+)", line)
        if match:
            targets.append(match.group(1))
    return targets


def validate_host_port(target, default_port=None):
    cleaned = str(target).strip()
    if not cleaned or not HOST_PORT_RE.fullmatch(cleaned):
        raise ValueError("Invalid Wi-Fi address. Expected host:port or IP (e.g. 192.168.1.25:5555).")
    if ":" not in cleaned and default_port is not None:
        cleaned = f"{cleaned}:{int(default_port)}"
    return cleaned


def pair_wifi_device(host_port, pairing_code):
    target = validate_host_port(host_port)
    code = str(pairing_code).strip()
    if not PAIR_CODE_RE.fullmatch(code):
        raise ValueError("Invalid pairing code. Expected 4 to 12 digits.")

    res = _run_adb(["pair", target], timeout=15, input_text=f"{code}\n")
    combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    if res.returncode != 0 or "successfully paired" not in combined.lower():
        raise RuntimeError(combined or f"Failed to pair with {target}")

    time.sleep(0.5)
    mdns_targets = discover_mdns_targets()
    connected_target = None
    for candidate in mdns_targets:
        try:
            connect_wifi_device(candidate)
            connected_target = candidate
            break
        except RuntimeError:
            pass
    return combined, connected_target


def connect_wifi_device(host_port):
    target = validate_host_port(host_port, default_port=5555)
    res = _run_adb(["connect", target], timeout=10)
    combined = ((res.stdout or "") + "\n" + (res.stderr or "")).strip()
    lower = combined.lower()
    if res.returncode != 0 or ("connected to" not in lower and "already connected" not in lower):
        raise RuntimeError(combined or f"Could not connect to {target}")
    return target, combined


def enable_wifi_tcpip(port=5555):
    authorized, unauthorized = list_adb_devices()
    usb_devices = [s for s in authorized if not _is_network_serial(s)]
    if not usb_devices:
        if unauthorized:
            raise RuntimeError("USB Android device is unauthorized. Tap 'Allow USB debugging' on your phone.")
        raise RuntimeError("Plug your phone in via USB once to switch it to Wi-Fi TCP/IP mode.")

    serial = usb_devices[0]
    ip_res = _run_adb(["-s", serial, "shell", "ip", "route"], timeout=6)
    ip_match = re.search(r"\bsrc\s+(\d+\.\d+\.\d+\.\d+)\b", ip_res.stdout or "")
    if not ip_match:
        raise RuntimeError("Could not determine phone Wi-Fi IP address. Ensure phone is connected to Wi-Fi.")
    phone_ip = ip_match.group(1)

    tcp_res = _run_adb(["-s", serial, "tcpip", str(int(port))], timeout=10)
    if tcp_res.returncode != 0:
        raise RuntimeError((tcp_res.stderr or tcp_res.stdout or "Failed to enable adb tcpip").strip())

    time.sleep(1.0)
    target, _ = connect_wifi_device(f"{phone_ip}:{int(port)}")
    return target


def check_adb_device(serial=None, wifi_target=None, adb_bin=None):
    binary = adb_bin or find_adb_binary()
    if not binary:
        return True, None, "usb"

    if serial and not SERIAL_RE.fullmatch(serial):
        raise ValueError("Invalid ADB device serial")

    authorized, unauthorized = list_adb_devices(adb_bin=binary)

    if serial:
        if serial in authorized:
            transport = "wifi" if _is_network_serial(serial) else "usb"
            return True, serial, transport
        if serial in unauthorized:
            return False, f"ADB device '{serial}' is unauthorized. Accept the debugging prompt on your phone.", "usb"
        if ":" in serial:
            try:
                connected_target, _ = connect_wifi_device(serial)
                return True, connected_target, "wifi"
            except RuntimeError as exc:
                return False, str(exc), "wifi"
        return False, f"ADB device '{serial}' not found.", "usb"

    usb_devices = [s for s in authorized if not _is_network_serial(s)]
    if usb_devices:
        return True, usb_devices[0], "usb"

    wifi_devices = [s for s in authorized if _is_network_serial(s)]
    if wifi_devices:
        return True, wifi_devices[0], "wifi"

    if wifi_target:
        try:
            connected_target, _ = connect_wifi_device(wifi_target)
            return True, connected_target, "wifi"
        except RuntimeError:
            pass

    for candidate in discover_mdns_targets():
        try:
            connected_target, _ = connect_wifi_device(candidate)
            return True, connected_target, "wifi"
        except RuntimeError:
            pass

    if unauthorized:
        return False, "Android device is unauthorized. Unlock your phone and tap 'Allow debugging'.", "usb"

    return (
        False,
        "No Android device found via USB or Wi-Fi. Pair Wireless Debugging in BTPlay ('Pair Wi-Fi') or connect USB.",
        "wifi",
    )


def check_adb_usb_device(serial=None, adb_bin=None):
    ready, detail, _ = check_adb_device(serial=serial, adb_bin=adb_bin)
    return ready, detail


def resolve_tuning_profile(tuning="auto", transport="usb"):
    selected = (tuning or "auto").lower()
    if selected not in VALID_TUNING_PROFILES:
        raise ValueError(f"Unsupported tuning profile '{tuning}'")
    if selected == "auto":
        if transport == "usb":
            return "usb", dict(TUNING_PRESETS["usb"])
        band = detect_wifi_band()
        key = "wifi_5ghz" if band == "5ghz" else "wifi_24ghz"
        return key, dict(TUNING_PRESETS[key])
    return selected, dict(TUNING_PRESETS[selected])


def build_scrcpy_command(
    scrcpy_bin,
    version=None,
    screen_off=True,
    fullscreen=False,
    audio=True,
    control=False,
    max_fps=None,
    bit_rate=None,
    serial=None,
    max_size=None,
    video_codec=None,
    audio_buffer=25,
    video_buffer=0,
    audio_bit_rate=None,
):
    cmd = [scrcpy_bin, "--stay-awake", "--window-title", "BTPlay Display"]
    if serial:
        if not SERIAL_RE.fullmatch(serial):
            raise ValueError("Invalid ADB device serial")
        cmd.extend(["-s", serial])
    if screen_off:
        cmd.append("--turn-screen-off")
    if fullscreen:
        cmd.append("--fullscreen")
    if not control:
        cmd.append("--no-control")
    if max_size is not None:
        if int(max_size) <= 0:
            raise ValueError("max-size must be positive")
        cmd.extend(["--max-size", str(int(max_size))])
    if max_fps is not None:
        if int(max_fps) <= 0:
            raise ValueError("max-fps must be positive")
        cmd.extend(["--max-fps", str(int(max_fps))])
    if bit_rate:
        if not re.fullmatch(r"[0-9]+[MKmk]?", str(bit_rate)):
            raise ValueError("Invalid bit-rate format (e.g. 8M or 16M)")
        flag = "--video-bit-rate" if (version and version >= (2, 0)) else "--bit-rate"
        cmd.extend([flag, str(bit_rate)])
    if video_codec:
        codec = str(video_codec).lower()
        if codec not in VALID_VIDEO_CODECS:
            raise ValueError(f"Unsupported video codec '{video_codec}'")
        if version and version >= (2, 0):
            cmd.extend(["--video-codec", codec])
    if version and version >= (2, 0):
        if int(video_buffer) < 0:
            raise ValueError("video-buffer cannot be negative")
        cmd.extend(["--video-buffer", str(int(video_buffer))])
        if audio:
            if int(audio_buffer) < 5:
                raise ValueError("audio-buffer must be at least 5 ms")
            cmd.extend(["--audio-buffer", str(int(audio_buffer))])
            if audio_bit_rate:
                if not re.fullmatch(r"[0-9]+[MKmk]?", str(audio_bit_rate)):
                    raise ValueError("Invalid audio-bit-rate format (e.g. 64K or 128K)")
                cmd.extend(["--audio-bit-rate", str(audio_bit_rate)])
        else:
            cmd.append("--no-audio")
    return cmd


class DisplayMirror:
    def __init__(
        self,
        screen_off=True,
        fullscreen=False,
        audio=True,
        control=False,
        max_fps=None,
        bit_rate=None,
        serial=None,
        max_size=None,
        video_codec=None,
        audio_buffer=None,
        wifi_target=None,
        tuning="auto",
        on_log=None,
    ):
        self.screen_off = screen_off
        self.fullscreen = fullscreen
        self.audio = audio
        self.control = control
        self.max_fps = max_fps
        self.bit_rate = bit_rate
        self.serial = serial
        self.max_size = max_size
        self.video_codec = video_codec
        self.audio_buffer = audio_buffer
        self.wifi_target = wifi_target
        self.tuning = tuning
        self.on_log = on_log or print
        self._proc = None

    def start(self):
        scrcpy_bin = find_scrcpy_binary()
        if not scrcpy_bin:
            raise RuntimeError("scrcpy is not installed. Run './install.sh' to install it.")

        version = get_scrcpy_version(scrcpy_bin)
        if version and version < (2, 0) and self.audio:
            self.on_log(
                f"Note: scrcpy {version[0]}.{version[1]} does not support audio forwarding. "
                "Re-run './install.sh' to install scrcpy 5.0.1 for video + audio."
            )

        ready, detail, transport = check_adb_device(
            serial=self.serial,
            wifi_target=self.wifi_target,
        )
        if not ready:
            raise RuntimeError(detail)

        profile_key, defaults = resolve_tuning_profile(self.tuning, transport=transport)
        eff_max_size = self.max_size if self.max_size is not None else defaults["max_size"]
        eff_max_fps = self.max_fps if self.max_fps is not None else defaults["max_fps"]
        eff_bit_rate = self.bit_rate or defaults["bit_rate"]
        eff_codec = self.video_codec or defaults["video_codec"]
        eff_video_buf = defaults["video_buffer"]
        eff_audio_buf = self.audio_buffer if self.audio_buffer is not None else defaults["audio_buffer"]
        eff_audio_rate = defaults["audio_bit_rate"]

        cmd = build_scrcpy_command(
            scrcpy_bin=scrcpy_bin,
            version=version,
            screen_off=self.screen_off,
            fullscreen=self.fullscreen,
            audio=self.audio,
            control=self.control,
            max_fps=eff_max_fps,
            bit_rate=eff_bit_rate,
            serial=detail,
            max_size=eff_max_size,
            video_codec=eff_codec,
            audio_buffer=eff_audio_buf,
            video_buffer=eff_video_buf,
            audio_bit_rate=eff_audio_rate,
        )
        spawn_kwargs = _desktop_user_spawn_kwargs()
        audio_label = "on" if (self.audio and (not version or version >= (2, 0))) else "off"
        screen_label = "off" if self.screen_off else "on"
        self.on_log(
            f"Starting {transport.upper()} display mirror ({detail}, profile={profile_key}, "
            f"screen {screen_label}, audio {audio_label}, {eff_bit_rate} {eff_codec})..."
        )
        self._proc = subprocess.Popen(cmd, **spawn_kwargs)
        return self._proc

    def wait(self):
        if self._proc is None:
            return 0
        return self._proc.wait()

    def stop(self):
        if self._proc is None:
            return
        if self._proc.poll() is None:
            self._proc.terminate()
            try:
                self._proc.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                self._proc.kill()
                self._proc.wait()
        self._proc = None
