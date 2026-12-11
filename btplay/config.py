import json
import os
import pwd
import re
from btplay.input_reader import parse_keymap_data
from btplay.presets import PRESETS, default_bt_name, get_preset

PROFILE_NAME_RE = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}$")
VALID_SESSION_MODES = ("bt_only", "screen_only", "bt_and_screen")


def validate_profile_name(name):
    if not isinstance(name, str) or not PROFILE_NAME_RE.fullmatch(name):
        raise ValueError(
            "Invalid profile name. Use 1-48 alphanumeric characters, '-' or '_'."
        )
    return name


def resolve_desktop_user():
    if os.geteuid() == 0:
        pkexec_uid = os.environ.get("PKEXEC_UID", "").strip()
        if pkexec_uid.isdigit():
            uid = int(pkexec_uid)
            if uid != 0:
                try:
                    pw = pwd.getpwuid(uid)
                    if os.path.isdir(pw.pw_dir):
                        return pw
                except KeyError:
                    pass
        sudo_user = os.environ.get("SUDO_USER", "").strip()
        if sudo_user and sudo_user != "root":
            try:
                pw = pwd.getpwnam(sudo_user)
                if pw.pw_uid != 0 and os.path.isdir(pw.pw_dir):
                    return pw
            except KeyError:
                pass
        return None
    try:
        return pwd.getpwuid(os.getuid())
    except KeyError:
        return None


def _resolve_owner_context():
    pw = resolve_desktop_user()
    if pw is not None:
        return pw.pw_dir, pw.pw_uid, pw.pw_gid
    if os.geteuid() == 0:
        return os.path.expanduser("~"), 0, 0
    return os.path.expanduser("~"), os.getuid(), os.getgid()


def get_config_dir():
    home_dir, _, _ = _resolve_owner_context()
    if os.geteuid() != 0:
        xdg_home = os.environ.get("XDG_CONFIG_HOME", "").strip()
        if xdg_home and os.path.isabs(xdg_home):
            return os.path.join(xdg_home, "btplay")
    return os.path.join(home_dir, ".config", "btplay")


def get_config_path():
    return os.path.join(get_config_dir(), "config.json")


def get_profiles_dir():
    return os.path.join(get_config_dir(), "profiles")


def _ensure_private_dir(path):
    _, uid, gid = _resolve_owner_context()
    parent = os.path.dirname(path)
    if parent and not os.path.exists(parent):
        os.makedirs(parent, mode=0o700, exist_ok=True)
        if os.geteuid() == 0 and uid != 0:
            os.chown(parent, uid, gid)
    os.makedirs(path, mode=0o700, exist_ok=True)
    os.chmod(path, 0o700)
    if os.geteuid() == 0 and uid != 0:
        os.chown(path, uid, gid)


def _write_private_json(path, payload):
    _, uid, gid = _resolve_owner_context()
    _ensure_private_dir(os.path.dirname(path))
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
    finally:
        if os.path.exists(path):
            os.chmod(path, 0o600)
            if os.geteuid() == 0 and uid != 0:
                os.chown(path, uid, gid)


def config_exists():
    return os.path.isfile(get_config_path())


def load_config():
    path = get_config_path()
    if not os.path.isfile(path):
        return {
            "preset": "default",
            "device_name": default_bt_name("default"),
            "device_by_id": "",
            "device_name_match": "",
            "device_path": "",
            "mouse_by_id": "",
            "mouse_name_match": "",
            "mouse_path": "",
            "grab": True,
            "auto_setup": True,
            "display_enabled": False,
            "session_mode": "bt_only",
            "standby_on_connect": True,
            "display_screen_off": True,
            "display_audio": True,
            "display_fullscreen": False,
            "display_max_fps": "",
            "display_bit_rate": "",
            "display_max_size": "",
            "display_video_codec": "",
            "display_serial": "",
        }
    with open(path, "r", encoding="utf-8") as handle:
        data = json.load(handle)
    if not isinstance(data, dict):
        raise ValueError(f"Invalid configuration format in {path}")
    preset = str(data.get("preset") or "default")
    display_enabled = bool(data.get("display_enabled", False))
    session_mode = str(data.get("session_mode") or ("bt_and_screen" if display_enabled else "bt_only"))
    if session_mode not in VALID_SESSION_MODES:
        session_mode = "bt_only"
    return {
        "preset": preset,
        "device_name": str(data.get("device_name") or default_bt_name(preset)),
        "device_by_id": str(data.get("device_by_id") or ""),
        "device_name_match": str(data.get("device_name_match") or ""),
        "device_path": str(data.get("device_path") or ""),
        "mouse_by_id": str(data.get("mouse_by_id") or ""),
        "mouse_name_match": str(data.get("mouse_name_match") or ""),
        "mouse_path": str(data.get("mouse_path") or ""),
        "grab": bool(data.get("grab", True)),
        "auto_setup": bool(data.get("auto_setup", True)),
        "display_enabled": display_enabled,
        "session_mode": session_mode,
        "standby_on_connect": bool(data.get("standby_on_connect", True)),
        "display_screen_off": bool(data.get("display_screen_off", True)),
        "display_audio": bool(data.get("display_audio", True)),
        "display_fullscreen": bool(data.get("display_fullscreen", False)),
        "display_max_fps": str(data.get("display_max_fps") or ""),
        "display_bit_rate": str(data.get("display_bit_rate") or ""),
        "display_max_size": str(data.get("display_max_size") or ""),
        "display_video_codec": str(data.get("display_video_codec") or ""),
        "display_serial": str(data.get("display_serial") or ""),
    }


def save_config(cfg):
    preset = str(cfg.get("preset") or "default")
    session_mode = str(
        cfg.get("session_mode")
        or ("bt_and_screen" if bool(cfg.get("display_enabled", False)) else "bt_only")
    )
    if session_mode not in VALID_SESSION_MODES:
        session_mode = "bt_only"
    display_enabled = bool(cfg.get("display_enabled", session_mode != "bt_only"))
    payload = {
        "preset": preset,
        "device_name": str(cfg.get("device_name") or default_bt_name(preset)),
        "device_by_id": str(cfg.get("device_by_id") or ""),
        "device_name_match": str(cfg.get("device_name_match") or ""),
        "device_path": str(cfg.get("device_path") or ""),
        "mouse_by_id": str(cfg.get("mouse_by_id") or ""),
        "mouse_name_match": str(cfg.get("mouse_name_match") or ""),
        "mouse_path": str(cfg.get("mouse_path") or ""),
        "grab": bool(cfg.get("grab", True)),
        "auto_setup": bool(cfg.get("auto_setup", True)),
        "display_enabled": display_enabled,
        "session_mode": session_mode,
        "standby_on_connect": bool(cfg.get("standby_on_connect", True)),
        "display_screen_off": bool(cfg.get("display_screen_off", True)),
        "display_audio": bool(cfg.get("display_audio", True)),
        "display_fullscreen": bool(cfg.get("display_fullscreen", False)),
        "display_max_fps": str(cfg.get("display_max_fps") or ""),
        "display_bit_rate": str(cfg.get("display_bit_rate") or ""),
        "display_max_size": str(cfg.get("display_max_size") or ""),
        "display_video_codec": str(cfg.get("display_video_codec") or ""),
        "display_serial": str(cfg.get("display_serial") or ""),
    }
    _write_private_json(get_config_path(), payload)
    return payload


def list_custom_profiles():
    profiles_dir = get_profiles_dir()
    if not os.path.isdir(profiles_dir):
        return []
    names = []
    for entry in sorted(os.listdir(profiles_dir)):
        if entry.endswith(".json"):
            stem = entry[:-5]
            if PROFILE_NAME_RE.fullmatch(stem):
                names.append(stem)
    return names


def _custom_profile_path(name):
    validate_profile_name(name)
    profiles_dir = os.path.realpath(get_profiles_dir())
    target = os.path.realpath(os.path.join(profiles_dir, f"{name}.json"))
    if not target.startswith(profiles_dir + os.sep):
        raise ValueError("Invalid profile path")
    return target


def save_custom_profile(name, bindings, device_name=None, mode="gamepad"):
    validate_profile_name(name)
    data = {
        "mode": mode,
        "device_name": device_name or default_bt_name(name),
        "bindings": bindings,
    }
    parse_keymap_data(data)
    path = _custom_profile_path(name)
    _write_private_json(path, data)
    return path


def resolve_keymap(preset_or_profile=None, keymap_path=None, cfg=None):
    if keymap_path:
        real_path = os.path.realpath(keymap_path)
        if not os.path.isfile(real_path):
            raise FileNotFoundError(f"Keymap file not found: {keymap_path}")
        with open(real_path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        parsed = parse_keymap_data(raw)
        stem = os.path.splitext(os.path.basename(real_path))[0]
        parsed["source"] = real_path
        parsed["preset_name"] = stem
        parsed["default_device_name"] = str(raw.get("device_name") or default_bt_name(stem))
        return parsed

    active_cfg = cfg if cfg is not None else load_config()
    target = preset_or_profile or active_cfg.get("preset") or "default"

    if target in PRESETS:
        spec = get_preset(target)
        parsed = parse_keymap_data(
            {
                "mode": spec["mode"],
                "device_by_id": active_cfg.get("device_by_id", ""),
                "device_name_match": active_cfg.get("device_name_match", ""),
                "bindings": spec["bindings"],
            }
        )
        parsed["source"] = f"preset:{target}"
        parsed["preset_name"] = target
        parsed["default_device_name"] = spec["default_name"]
        return parsed

    profile_path = _custom_profile_path(target)
    if os.path.isfile(profile_path):
        with open(profile_path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        parsed = parse_keymap_data(raw)
        if not parsed.get("device_by_id"):
            parsed["device_by_id"] = active_cfg.get("device_by_id", "")
        if not parsed.get("device_name_match"):
            parsed["device_name_match"] = active_cfg.get("device_name_match", "")
        parsed["source"] = profile_path
        parsed["preset_name"] = target
        parsed["default_device_name"] = str(raw.get("device_name") or default_bt_name(target))
        return parsed

    available = ", ".join(list(PRESETS.keys()) + list_custom_profiles())
    raise ValueError(f"Unknown preset or profile '{target}'. Available: {available}")
