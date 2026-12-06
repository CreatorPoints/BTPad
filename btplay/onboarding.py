import os
import sys
from btplay.bluez_setup import enable_gamepad_mode, is_gamepad_bluez_configured
from btplay.bt_hid import sanitize_device_name
from btplay.config import (
    get_config_path,
    list_custom_profiles,
    load_config,
    resolve_keymap,
    save_config,
)
from btplay.deps import ensure_dependencies, missing_dependencies
from btplay.devices import (
    discover_keyboards,
    discover_mice,
    select_device_interactive,
    select_keyboard_interactive,
)
from btplay.presets import PRESETS, default_bt_name, list_presets


def _prompt_preset(current_preset):
    presets = list_presets()
    custom = list_custom_profiles()
    options = [
        (p["name"], p["mode"], p["description"], p["default_name"])
        for p in presets
    ]
    for name in custom:
        if name not in PRESETS:
            resolved = resolve_keymap(preset_or_profile=name)
            options.append(
                (
                    name,
                    resolved["mode"],
                    "Custom user profile",
                    resolved.get("default_device_name") or default_bt_name(name),
                )
            )

    print("\nAvailable presets:")
    default_idx = 1
    for idx, (name, mode, desc, _) in enumerate(options, start=1):
        marker = " (current)" if name == current_preset else ""
        if name == current_preset:
            default_idx = idx
        print(f"  {idx}. {name:<12} [{mode}] - {desc}{marker}")

    while True:
        raw = input(f"Select preset [1-{len(options)}] (default {default_idx}): ").strip()
        if not raw:
            return options[default_idx - 1]
        if raw.isdigit():
            choice = int(raw)
            if 1 <= choice <= len(options):
                return options[choice - 1]
        print("Invalid selection. Enter a number from the list.")


def _prompt_device_name(default_name):
    while True:
        raw = input(f"Bluetooth device name [{default_name}]: ").strip()
        candidate = raw or default_name
        try:
            return sanitize_device_name(candidate)
        except ValueError as exc:
            print(f"Invalid name: {exc}")


def _is_auto_bt_name(name):
    if not name:
        return True
    if name in ("BTPlay Gamepad", "eFootball BT Gamepad"):
        return True
    return name.endswith(" BTPlay")


def run_init_wizard(configure_bluez=True, install_missing_deps=True, auto_start=False):
    print("BTPlay Setup")
    print("------------")

    missing = missing_dependencies()
    if missing:
        print(f"Missing system dependencies: {', '.join(missing)}")
        if install_missing_deps and sys.stdin.isatty():
            answer = input("Install required system dependencies now? [Y/n]: ").strip().lower()
            if answer in ("", "y", "yes"):
                ensure_dependencies(force=True)
            else:
                print("Skipped dependency installation. Run 'sudo btplay start' or install them manually.")

    existing = load_config()
    preset_name, preset_mode, _, preset_bt_name = _prompt_preset(existing.get("preset", "default"))

    selected_kb = None
    selected_mouse = None

    if "python:evdev" not in missing_dependencies():
        keyboards, permission_denied = discover_keyboards(include_all=False)
        if keyboards:
            selected_kb = select_keyboard_interactive(keyboards)
        elif permission_denied:
            print(
                "\nCannot read /dev/input/event* as a non-root user. "
                "Re-run with 'sudo btplay init' to pick devices, or press Enter to auto-detect at start."
            )
        else:
            print("\nNo keyboard detected right now. Auto-detection will run on start.")

        if preset_mode == "kbm":
            mice, mouse_perm_denied = discover_mice(include_all=False)
            external_mice = [m for m in mice if m.is_external]
            mouse_pool = external_mice or mice
            if external_mice:
                selected_mouse = select_device_interactive(mouse_pool, label="mouse")
            elif mice:
                print("\nNo external USB mouse detected (only built-in touchpad found); skipping mouse selection.")
            elif not mouse_perm_denied:
                print("\nNo mouse detected right now. External USB mouse will be auto-detected on start.")

    suggested_name = existing.get("device_name") or preset_bt_name
    if existing.get("preset") != preset_name and _is_auto_bt_name(suggested_name):
        suggested_name = preset_bt_name
    device_name = _prompt_device_name(suggested_name)

    new_cfg = {
        "preset": preset_name,
        "device_name": device_name,
        "device_by_id": selected_kb.by_id if selected_kb else existing.get("device_by_id", ""),
        "device_name_match": selected_kb.name if selected_kb else existing.get("device_name_match", ""),
        "device_path": selected_kb.path if selected_kb else existing.get("device_path", ""),
        "mouse_by_id": selected_mouse.by_id if selected_mouse else existing.get("mouse_by_id", ""),
        "mouse_name_match": selected_mouse.name if selected_mouse else existing.get("mouse_name_match", ""),
        "mouse_path": selected_mouse.path if selected_mouse else existing.get("mouse_path", ""),
        "grab": existing.get("grab", True),
    }
    saved = save_config(new_cfg)
    print(f"\nSaved configuration to {get_config_path()}")

    if configure_bluez and not is_gamepad_bluez_configured():
        if os.geteuid() == 0:
            answer = input(
                "\nBlueZ input plugin must be disabled (--noplugin=input) for Bluetooth HID mode.\n"
                "Apply systemd drop-in and restart bluetooth now? [Y/n]: "
            ).strip().lower()
            if answer in ("", "y", "yes"):
                enable_gamepad_mode()
                print("BlueZ configured for BTPlay.")
        else:
            print(
                "\nNote: BlueZ --noplugin=input is not configured yet. "
                "Run 'sudo btplay bluez setup' or 'sudo btplay start' when ready."
            )

    if auto_start:
        print("Setup complete. Starting BTPlay...")
    else:
        print("Setup complete. Start anytime with: sudo btplay start")
    return saved
