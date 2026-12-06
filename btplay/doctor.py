import os
import shutil
import subprocess
import sys
from btplay.bluez_setup import get_bluez_status
from btplay.config import config_exists, get_config_path, load_config, resolve_keymap
from btplay.deps import find_bluetoothd_binary, missing_dependencies
from btplay.display import detect_wifi_band, find_scrcpy_binary, get_scrcpy_version, list_adb_devices
from btplay.hid_descriptor import (
    HID_REPORT_DESCRIPTOR,
    KBM_HID_REPORT_DESCRIPTOR,
    GamepadState,
    KeyboardMouseState,
)


def run_hid_self_test(keymap_data=None):
    if keymap_data is None:
        keymap_data = resolve_keymap("default")

    state = GamepadState()
    assert len(HID_REPORT_DESCRIPTOR) == 90

    state.apply_actions(["LS_UP", "LS_RIGHT", "R2"])
    pkt = state.to_interrupt_packet()
    assert len(pkt) == 11
    assert pkt[0] == 0xA1 and pkt[1] == 0x01
    assert state.lx == 255 and state.ly == 0
    assert (state.buttons & (1 << 9)) != 0
    assert state.r2_axis == 255

    state.apply_actions(["R1", "X"])
    assert (state.buttons & (1 << 7)) != 0
    assert (state.buttons & (1 << 3)) != 0

    state.apply_actions(["L2", "A"])
    assert state.l2_axis == 255
    assert (state.buttons & (1 << 8)) != 0
    assert (state.buttons & (1 << 0)) != 0

    state.apply_actions(["RS_UP", "RS_LEFT", "DPAD_UP"])
    assert state.rx == 0 and state.ry == 0 and state.hat == 0

    state.apply_actions([])
    assert state.lx == 128 and state.ly == 128 and state.rx == 128 and state.ry == 128
    assert state.hat == 8 and state.buttons == 0 and state.l2_axis == 0 and state.r2_axis == 0

    assert len(KBM_HID_REPORT_DESCRIPTOR) > 0
    kbm = KeyboardMouseState()
    kbm.modifiers = 0x02
    kbm.keys = [0x1A]
    kbm_kbd_pkt = kbm.to_keyboard_packet()
    assert len(kbm_kbd_pkt) == 10
    assert kbm_kbd_pkt[:3] == b"\xA1\x01\x02"
    kbm.mouse_buttons = 0x01
    kbm_mouse_pkt = kbm.to_mouse_packet(dx=10, dy=-15, wheel=1)
    assert len(kbm_mouse_pkt) == 6
    assert kbm_mouse_pkt[:3] == b"\xA1\x02\x01"

    return len(keymap_data["code_map"])


def _check_adapter():
    if shutil.which("hciconfig") is None:
        return False, "hciconfig not installed"
    try:
        res = subprocess.run(["hciconfig"], capture_output=True, text=True, check=False)
    except OSError as exc:
        return False, str(exc)
    out = res.stdout.strip()
    if not out:
        return False, "No Bluetooth adapter detected"
    first_line = out.splitlines()[0]
    is_up = "UP RUNNING" in out
    return is_up, first_line


def run_doctor():
    has_failure = False
    print("BTPlay Doctor")
    print("-------------")
    print(f"[OK] Python {sys.version.split()[0]}")

    missing = missing_dependencies()
    if missing:
        has_failure = True
        print(f"[FAIL] Missing dependencies: {', '.join(missing)}")
        print("       Fix: sudo btplay start --auto-setup (or install system packages)")
    else:
        print(f"[OK] System dependencies present (bluetoothd: {find_bluetoothd_binary()})")

    try:
        cfg = load_config()
        keymap_data = resolve_keymap("default")
        binding_count = run_hid_self_test(keymap_data)
        print(f"[OK] HID descriptor & report self-test passed ({binding_count} gamepad bindings + KBM)")
    except Exception as exc:
        has_failure = True
        print(f"[FAIL] HID self-test failed: {exc}")

    if config_exists():
        cfg = load_config()
        print(
            f"[OK] User config: {get_config_path()} "
            f"(preset={cfg['preset']}, name='{cfg['device_name']}')"
        )
    else:
        print(f"[WARN] No user config yet at {get_config_path()} (run 'btplay init')")

    bluez = get_bluez_status()
    if bluez["service_active"]:
        print("[OK] bluetooth.service is active")
    else:
        print("[WARN] bluetooth.service is not active")

    if bluez["configured"]:
        print(f"[OK] BlueZ gamepad drop-in configured ({bluez['dropin_file']})")
    else:
        print("[WARN] BlueZ --noplugin=input not configured (run 'sudo btplay bluez setup')")

    adapter_up, adapter_info = _check_adapter()
    if adapter_up:
        print(f"[OK] Bluetooth adapter ready ({adapter_info})")
    else:
        print(f"[WARN] Bluetooth adapter status: {adapter_info}")

    if "python:evdev" not in missing:
        from btplay.devices import discover_keyboards, discover_mice

        keyboards, perm_denied = discover_keyboards(include_all=False)
        mice, mouse_perm_denied = discover_mice(include_all=False)
        if keyboards or mice:
            ext_kb = sum(1 for kb in keyboards if kb.is_external)
            ext_mouse = sum(1 for m in mice if m.is_external)
            print(
                f"[OK] Input devices: {len(keyboards)} keyboards ({ext_kb} external), "
                f"{len(mice)} mice ({ext_mouse} external)"
            )
        elif (perm_denied or mouse_perm_denied) and os.geteuid() != 0:
            print("[WARN] Cannot inspect /dev/input/event* without sudo or 'input' group")
        else:
            print("[WARN] No keyboards or mice detected")

    scrcpy_bin = find_scrcpy_binary()
    scrcpy_ver = get_scrcpy_version(scrcpy_bin) if scrcpy_bin else None
    if scrcpy_bin and scrcpy_ver:
        if scrcpy_ver >= (2, 0):
            band = detect_wifi_band()
            adb_auth, _ = list_adb_devices()
            adb_summary = ", ".join(adb_auth) if adb_auth else "none connected"
            print(
                f"[OK] USB/Wi-Fi display + audio mirror ready ({scrcpy_bin}, scrcpy {scrcpy_ver[0]}.{scrcpy_ver[1]}, "
                f"Wi-Fi {band}, ADB: {adb_summary})"
            )
        else:
            print(
                f"[WARN] scrcpy {scrcpy_ver[0]}.{scrcpy_ver[1]} ({scrcpy_bin}) supports video only; "
                "re-run './install.sh' to install scrcpy 5.0.1 for audio"
            )
    else:
        print("[WARN] scrcpy not installed (optional for USB display + audio; run './install.sh')")

    return 1 if has_failure else 0
