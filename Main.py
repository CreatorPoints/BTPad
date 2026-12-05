import argparse
import os
import resource
import signal
import sys
import threading
from deps import ensure_dependencies, missing_dependencies
from hid_descriptor import HID_REPORT_DESCRIPTOR, GamepadState

DEFAULT_KEYMAP_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "keymap.json")


def _disable_core_dumps():
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ValueError, OSError):
        pass


def _print_controls(bindings):
    reverse = {}
    for key_name, action in bindings.items():
        short_key = key_name.removeprefix("KEY_")
        reverse.setdefault(action, []).append(short_key)

    def fmt(action):
        return "/".join(reverse.get(action, ["-"]))

    print("\neFootball Mobile Controls (External Keyboard):")
    print(f"  Move (Left Stick)   : {fmt('LS_UP')}/{fmt('LS_LEFT')}/{fmt('LS_DOWN')}/{fmt('LS_RIGHT')}")
    print(f"  Skills / RS         : {fmt('RS_UP')}/{fmt('RS_LEFT')}/{fmt('RS_DOWN')}/{fmt('RS_RIGHT')}")
    print(f"  Pass / Pressure (A) : {fmt('A')}")
    print(f"  Cross / Slide (B)   : {fmt('B')}")
    print(f"  Shoot / Clear (X)   : {fmt('X')}")
    print(f"  Through Ball (Y)    : {fmt('Y')}")
    print(f"  Sprint / Dash (R2)  : {fmt('R2')}")
    print(f"  Cursor / 1-2 (L1)   : {fmt('L1')}")
    print(f"  Match-up / Shield(L2): {fmt('L2')}")
    print(f"  CloseCtrl/Mod (R1)  : {fmt('R1')}")
    print(f"  D-Pad Mentality     : {fmt('DPAD_UP')}/{fmt('DPAD_DOWN')}/{fmt('DPAD_LEFT')}/{fmt('DPAD_RIGHT')}")
    print(f"  Pause / Select      : {fmt('START')} / {fmt('SELECT')}")
    print("  Quit                : Ctrl+C on laptop keyboard\n")


def _run_self_test(keymap_path):
    from input_reader import load_keymap

    config = load_keymap(keymap_path)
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

    assert not missing_dependencies()
    print(f"Self-test passed: {len(config['code_map'])} key bindings verified, 11-byte HID report OK.")
    return 0


def _ensure_bluez_ready(auto_setup, enable_fn, is_configured_fn):
    if is_configured_fn():
        return
    if auto_setup:
        print("Configuring BlueZ (--noplugin=input) for Bluetooth HID Gamepad...")
        enable_fn()
        return
    answer = input(
        "BlueZ input plugin must be disabled (--noplugin=input) to emulate a Bluetooth Gamepad.\n"
        "Apply temporary systemd drop-in and restart bluetooth now? [Y/n]: "
    ).strip().lower()
    if answer in ("", "y", "yes"):
        enable_fn()
    else:
        raise RuntimeError("BlueZ setup declined. Run with --setup-bluez or enable manually.")


def main():
    _disable_core_dumps()

    parser = argparse.ArgumentParser(description="External USB Keyboard to Bluetooth eFootball Gamepad")
    parser.add_argument("--keymap", default=DEFAULT_KEYMAP_PATH)
    parser.add_argument("--device", default=None)
    parser.add_argument("--name", default="eFootball BT Gamepad")
    parser.add_argument("--no-grab", action="store_true")
    parser.add_argument("--auto-setup", action="store_true")
    parser.add_argument("--setup-bluez", action="store_true")
    parser.add_argument("--restore-bluez", action="store_true")
    parser.add_argument("--install-deps", action="store_true")
    parser.add_argument("--no-install-deps", action="store_true")
    parser.add_argument("--test", action="store_true")
    args = parser.parse_args()

    if args.install_deps:
        ensure_dependencies(force=True)
        return 0

    if not args.no_install_deps:
        ensure_dependencies(force=False)

    from bluez_setup import (
        enable_gamepad_mode,
        is_gamepad_bluez_configured,
        restore_normal_mode,
    )
    from bt_hid import BluetoothGamepadServer, BluezInputConflictError
    from input_reader import KeyboardController, find_keyboard_device, load_keymap

    if args.test:
        return _run_self_test(args.keymap)

    if args.setup_bluez:
        enable_gamepad_mode()
        print("BlueZ configured for BT Gamepad (--noplugin=input).")
        return 0

    if args.restore_bluez:
        restore_normal_mode()
        print("BlueZ restored to default configuration.")
        return 0

    if os.geteuid() != 0:
        print("Root privileges required. Run with: sudo python3 Main.py", file=sys.stderr)
        return 1

    config = load_keymap(args.keymap)
    probe_dev = find_keyboard_device(config, args.device)
    dev_path = probe_dev.path
    dev_name = probe_dev.name
    probe_dev.close()
    print(f"Selected keyboard: {dev_name} ({dev_path})")
    _print_controls(config["bindings"])

    stop_requested = threading.Event()
    active_controller = {"ref": None}
    active_lock = threading.Lock()
    latest_payload = {"data": GamepadState().to_report_payload()}

    def on_disconnect():
        with active_lock:
            ctrl = active_controller["ref"]
            if ctrl is not None:
                ctrl.stop()

    server = BluetoothGamepadServer(
        device_name=args.name,
        on_log=print,
        get_report_cb=lambda: latest_payload["data"],
        on_disconnect=on_disconnect,
    )

    def handle_signal(_signum, _frame):
        stop_requested.set()
        with active_lock:
            ctrl = active_controller["ref"]
            if ctrl is not None:
                ctrl.stop()
        server.stop()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    try:
        _ensure_bluez_ready(args.auto_setup, enable_gamepad_mode, is_gamepad_bluez_configured)
        try:
            server.start()
        except BluezInputConflictError:
            enable_gamepad_mode()
            server.start()

        while not stop_requested.is_set():
            peer = server.wait_for_connection()
            if peer is None or stop_requested.is_set():
                break
            print(f"Phone connected ({peer}). External keyboard is now active for eFootball!")
            dev = find_keyboard_device(config, dev_path)
            controller = KeyboardController(dev, config["code_map"], grab=not args.no_grab)
            with active_lock:
                active_controller["ref"] = controller

            def on_state_change(state, packet, actions):
                latest_payload["data"] = state.to_report_payload()
                if not server.send_report(packet):
                    controller.stop()

            try:
                controller.run(on_state_change)
            finally:
                with active_lock:
                    active_controller["ref"] = None
                latest_payload["data"] = GamepadState().to_report_payload()
                print("Keyboard released.")
    finally:
        server.stop()

    return 0


if __name__ == "__main__":
    sys.exit(main())
