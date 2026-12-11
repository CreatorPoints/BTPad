import os
import re
import shutil
import subprocess
from btplay.config import resolve_desktop_user

VERSION_RE = re.compile(r"scrcpy\s+(\d+)\.(\d+)")
SERIAL_RE = re.compile(r"^[a-zA-Z0-9._:-]{1,96}$")
VALID_VIDEO_CODECS = ("h264", "h265", "av1", "vp8", "vp9")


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
        return {"env": env}

    pw = resolve_desktop_user()
    if pw is None or pw.pw_uid == 0:
        env = os.environ.copy()
        env["PATH"] = f"{base_path}:{env.get('PATH', '')}"
        return {"env": env}

    env = os.environ.copy()
    env["HOME"] = pw.pw_dir
    env["USER"] = pw.pw_name
    env["LOGNAME"] = pw.pw_name
    env["PATH"] = base_path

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


def list_adb_devices(adb_bin=None):
    binary = adb_bin or find_adb_binary()
    if not binary:
        return [], []
    res = subprocess.run(
        [binary, "devices"],
        capture_output=True,
        text=True,
        timeout=5,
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
        if ":" in dev_serial or "_adb-tls-connect" in dev_serial:
            continue
        if state == "device":
            authorized.append(dev_serial)
        elif state == "unauthorized":
            unauthorized.append(dev_serial)
    return authorized, unauthorized


def check_adb_usb_device(serial=None, adb_bin=None):
    binary = adb_bin or find_adb_binary()
    if not binary:
        return True, None

    if serial and not SERIAL_RE.fullmatch(serial):
        raise ValueError("Invalid ADB device serial")

    authorized, unauthorized = list_adb_devices(adb_bin=binary)

    if serial:
        if serial in authorized:
            return True, serial
        if serial in unauthorized:
            return False, f"ADB device '{serial}' is unauthorized. Accept the USB Debugging prompt on your phone."
        return False, f"USB Android device '{serial}' not found."

    if authorized:
        return True, authorized[0]
    if unauthorized:
        return False, "Android device is unauthorized. Unlock your phone and tap 'Allow USB debugging'."
    return False, (
        "No Android device detected over USB. Connect a USB data cable and enable Developer Options -> USB Debugging."
    )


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
        if screen_off and (version is None or version >= (2, 4)):
            cmd.extend(["--keyboard=disabled", "--mouse=disabled", "--gamepad=disabled"])
        else:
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
        cmd.extend(["--video-buffer", "0"])
        if audio:
            if int(audio_buffer) < 5:
                raise ValueError("audio-buffer must be at least 5 ms")
            cmd.extend(["--audio-buffer", str(int(audio_buffer))])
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
        audio_buffer=25,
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

        ready, detail = check_adb_usb_device(serial=self.serial)
        if not ready:
            raise RuntimeError(detail)

        cmd = build_scrcpy_command(
            scrcpy_bin=scrcpy_bin,
            version=version,
            screen_off=self.screen_off,
            fullscreen=self.fullscreen,
            audio=self.audio,
            control=self.control,
            max_fps=self.max_fps,
            bit_rate=self.bit_rate,
            serial=detail,
            max_size=self.max_size,
            video_codec=self.video_codec,
            audio_buffer=self.audio_buffer,
        )
        spawn_kwargs = _desktop_user_spawn_kwargs()
        audio_label = "on" if (self.audio and (not version or version >= (2, 0))) else "off"
        screen_label = "off" if self.screen_off else "on"
        self.on_log(
            f"Starting USB display mirror ({detail or 'auto'}, screen {screen_label}, audio {audio_label})..."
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
