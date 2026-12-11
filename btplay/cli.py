import argparse
import gc
import json
import os
import resource
import signal
import subprocess
import sys
import threading
from btplay import __version__
from btplay.bluez_setup import (
    enable_gamepad_mode,
    get_bluez_status,
    is_gamepad_bluez_configured,
    restore_normal_mode,
)
from btplay.config import (
    config_exists,
    list_custom_profiles,
    load_config,
    resolve_keymap,
    save_config,
    save_custom_profile,
    validate_profile_name,
)
from btplay.deps import ensure_dependencies
from btplay.display import DisplayMirror
from btplay.doctor import run_doctor
from btplay.hid_descriptor import GamepadState, KeyboardMouseState
from btplay.input_reader import parse_keymap_data
from btplay.onboarding import run_init_wizard
from btplay.presets import PRESETS, default_bt_name, list_presets


def _disable_core_dumps():
    try:
        resource.setrlimit(resource.RLIMIT_CORE, (0, 0))
    except (ValueError, OSError):
        pass


def _print_controls(bindings, title="Active Controls", mode="gamepad"):
    if mode == "kbm":
        print(f"\n{title} (Keyboard + Mouse Passthrough):")
        print("  Keyboard          : Full USB keyboard forwarded (WASD, Space, Shift, Ctrl, 1-9, Esc, etc.)")
        print("  Mouse             : Relative motion, scroll wheel, Left/Right/Middle/Side buttons")
        print("  Quit              : Ctrl+C on built-in laptop keyboard\n")
        return

    reverse = {}
    for key_name, action in bindings.items():
        short_key = key_name.removeprefix("KEY_")
        reverse.setdefault(action, []).append(short_key)

    def fmt(action):
        return "/".join(reverse.get(action, ["-"]))

    print(f"\n{title}:")
    print(f"  Left Stick        : {fmt('LS_UP')}/{fmt('LS_LEFT')}/{fmt('LS_DOWN')}/{fmt('LS_RIGHT')}")
    print(f"  Right Stick       : {fmt('RS_UP')}/{fmt('RS_LEFT')}/{fmt('RS_DOWN')}/{fmt('RS_RIGHT')}")
    print(f"  Face (A/B/X/Y)    : {fmt('A')} / {fmt('B')} / {fmt('X')} / {fmt('Y')}")
    print(f"  Bumpers (L1/R1)   : {fmt('L1')} / {fmt('R1')}")
    print(f"  Triggers (L2/R2)  : {fmt('L2')} / {fmt('R2')}")
    print(f"  D-Pad (U/D/L/R)   : {fmt('DPAD_UP')}/{fmt('DPAD_DOWN')}/{fmt('DPAD_LEFT')}/{fmt('DPAD_RIGHT')}")
    print(f"  Start / Select    : {fmt('START')} / {fmt('SELECT')}")
    print(f"  L3 / R3           : {fmt('THUMBL')} / {fmt('THUMBR')}")
    print("  Quit              : Ctrl+C\n")


def _ensure_bluez_ready(auto_setup):
    if is_gamepad_bluez_configured():
        return
    if auto_setup:
        print("Configuring BlueZ (--noplugin=input) for Bluetooth HID mode...")
        enable_gamepad_mode()
        return
    if not sys.stdin.isatty():
        raise RuntimeError("BlueZ setup required. Run with --auto-setup or 'sudo btplay bluez setup'.")
    answer = input(
        "BlueZ input plugin must be disabled (--noplugin=input) to emulate a Bluetooth HID device.\n"
        "Apply systemd drop-in and restart bluetooth now? [Y/n]: "
    ).strip().lower()
    if answer in ("", "y", "yes"):
        enable_gamepad_mode()
    else:
        raise RuntimeError("BlueZ setup declined. Run 'sudo btplay bluez setup' to configure manually.")


def _cmd_start(args):
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(line_buffering=True)

    if not args.no_install_deps:
        ensure_dependencies(force=False)

    if os.geteuid() != 0:
        print("Root privileges required. Run with: sudo btplay start", file=sys.stderr)
        return 1

    try:
        os.nice(-10)
    except OSError:
        pass

    if not config_exists() and not args.device and not args.keymap and not args.preset and sys.stdin.isatty():
        run_init_wizard(configure_bluez=False, install_missing_deps=False, auto_start=True)

    cfg = load_config()
    keymap_cfg = resolve_keymap(
        preset_or_profile=args.preset,
        keymap_path=args.keymap,
        cfg=cfg,
    )
    mode = keymap_cfg.get("mode", "gamepad")

    device_name = args.name or keymap_cfg.get("default_device_name") or default_bt_name(
        keymap_cfg["preset_name"]
    )

    from btplay.bt_hid import BluetoothGamepadServer, BluezInputConflictError, remove_bonded_devices
    from btplay.devices import resolve_keyboard_device, resolve_mouse_device
    from btplay.input_reader import KbmController, KeyboardController

    effective_dev_cfg = dict(keymap_cfg)
    if args.pick:
        effective_dev_cfg["device_by_id"] = ""
        effective_dev_cfg["device_name_match"] = ""
        effective_dev_cfg["device_path"] = ""
        effective_dev_cfg["mouse_by_id"] = ""
        effective_dev_cfg["mouse_name_match"] = ""
        effective_dev_cfg["mouse_path"] = ""
    else:
        effective_dev_cfg["device_path"] = cfg.get("device_path", "")
        effective_dev_cfg["mouse_by_id"] = cfg.get("mouse_by_id", "")
        effective_dev_cfg["mouse_name_match"] = cfg.get("mouse_name_match", "")
        effective_dev_cfg["mouse_path"] = cfg.get("mouse_path", "")

    probe_kbd = resolve_keyboard_device(
        effective_dev_cfg,
        explicit_path=args.device,
        interactive=args.pick or sys.stdin.isatty(),
    )
    kbd_path = probe_kbd.path
    kbd_name = probe_kbd.name
    probe_kbd.close()

    mouse_path = None
    mouse_name = None
    if mode == "kbm":
        try:
            probe_mouse = resolve_mouse_device(
                effective_dev_cfg,
                explicit_path=args.mouse,
                interactive=args.pick or sys.stdin.isatty(),
            )
            mouse_path = probe_mouse.path
            mouse_name = probe_mouse.name
            probe_mouse.close()
        except FileNotFoundError:
            if args.mouse:
                raise
            print("Note: No external USB mouse detected; running keyboard-only (pass --mouse to specify one).")

    grab_enabled = cfg.get("grab", True) and not args.no_grab
    print(f"Selected keyboard : {kbd_name} ({kbd_path})")
    if mode == "kbm" and mouse_path:
        print(f"Selected mouse    : {mouse_name} ({mouse_path})")
    print(f"Active profile    : {keymap_cfg['preset_name']} [{mode}]")
    print(f"Bluetooth name    : {device_name}")
    _print_controls(keymap_cfg["bindings"], mode=mode)

    stop_requested = threading.Event()
    capture_wanted = threading.Event()
    if not args.standby:
        capture_wanted.set()
    state_changed = threading.Event()
    active_controller = {"ref": None}
    active_lock = threading.Lock()
    idle_kbd = KeyboardMouseState().to_keyboard_payload()
    idle_mouse = KeyboardMouseState().to_mouse_payload()
    idle_kbd_packet = KeyboardMouseState().to_keyboard_packet()
    idle_mouse_packet = KeyboardMouseState().to_mouse_packet(0, 0, 0)
    idle_gamepad = GamepadState().to_report_payload()
    idle_gamepad_packet = GamepadState().to_interrupt_packet()
    latest_payload = {"kbd": idle_kbd, "gamepad": idle_gamepad}

    def get_report_cb(report_id=1):
        if mode == "kbm":
            if report_id == 2:
                return idle_mouse
            return latest_payload["kbd"]
        return latest_payload["gamepad"]

    def on_disconnect():
        if args.standby:
            capture_wanted.clear()
        state_changed.set()
        with active_lock:
            ctrl = active_controller["ref"]
            if ctrl is not None:
                ctrl.stop()

    server = BluetoothGamepadServer(
        device_name=device_name,
        on_log=print,
        get_report_cb=get_report_cb,
        on_disconnect=on_disconnect,
        mode=mode,
    )

    mirror = None
    if args.display:
        mirror = DisplayMirror(
            screen_off=not args.keep_screen_on,
            fullscreen=args.fullscreen,
            audio=not args.no_audio,
            control=False,
            max_fps=args.max_fps,
            bit_rate=args.bit_rate,
            serial=args.serial,
            max_size=args.max_size,
            video_codec=args.video_codec,
            on_log=print,
        )

    def handle_signal(_signum, _frame):
        stop_requested.set()
        capture_wanted.clear()
        state_changed.set()
        with active_lock:
            ctrl = active_controller["ref"]
            if ctrl is not None:
                ctrl.stop()
        server.stop()
        if mirror is not None:
            mirror.stop()

    signal.signal(signal.SIGINT, handle_signal)
    signal.signal(signal.SIGTERM, handle_signal)

    if args.stdin_stop:
        def _watch_stdin():
            try:
                while not stop_requested.is_set():
                    line = sys.stdin.readline()
                    if not line:
                        break
                    cmd_str = line.strip().upper()
                    if cmd_str == "STOP":
                        break
                    if cmd_str in ("CAPTURE", "START_INPUT", "RESUME"):
                        capture_wanted.set()
                        state_changed.set()
                    elif cmd_str in ("RELEASE", "PAUSE", "STANDBY"):
                        capture_wanted.clear()
                        state_changed.set()
                        with active_lock:
                            ctrl = active_controller["ref"]
                            if ctrl is not None:
                                ctrl.stop()
            except OSError:
                pass
            if not stop_requested.is_set():
                handle_signal(signal.SIGTERM, None)

        threading.Thread(target=_watch_stdin, daemon=True).start()

    try:
        _ensure_bluez_ready(args.auto_setup)
        if args.fresh:
            removed = remove_bonded_devices()
            if removed:
                print(f"Cleared stale paired phones: {', '.join(removed)}")
        try:
            server.start()
        except BluezInputConflictError:
            enable_gamepad_mode()
            server.start()

        if mirror is not None:
            mirror.start()

        print("INPUT_STATE:WAITING")
        while not stop_requested.is_set():
            if not server.is_connected():
                peer = server.wait_for_connection()
                if peer is None or stop_requested.is_set():
                    break
                if args.standby and not capture_wanted.is_set():
                    print("INPUT_STATE:STANDBY")
                    print(
                        f"Device connected ({peer}) in Standby. Keyboard & mouse stay on PC until you start input."
                    )
                else:
                    capture_wanted.set()

            while not stop_requested.is_set() and server.is_connected():
                if not capture_wanted.is_set():
                    state_changed.wait(timeout=0.5)
                    state_changed.clear()
                    continue

                print("INPUT_STATE:ACTIVE")
                print(
                    f"Input -> Phone active as '{device_name}'. Press Pause or RightCtrl+Esc (or click 'Pause Input -> PC') to release."
                )
                kbd_dev = resolve_keyboard_device(keymap_cfg, explicit_path=kbd_path)
                if mode == "kbm":
                    mouse_dev = (
                        resolve_mouse_device(keymap_cfg, explicit_path=mouse_path)
                        if mouse_path
                        else None
                    )
                    controller = KbmController(kbd_dev, mouse_device=mouse_dev, grab=grab_enabled)
                    with active_lock:
                        active_controller["ref"] = controller

                    def on_kbm_packet(state, packet):
                        if packet[1] == 0x01:
                            latest_payload["kbd"] = state.to_keyboard_payload()
                        return server.send_report(packet)

                    gc.collect()
                    try:
                        controller.run(on_kbm_packet)
                    finally:
                        with active_lock:
                            active_controller["ref"] = None
                        latest_payload["kbd"] = idle_kbd
                        if server.is_connected():
                            server.send_report(idle_kbd_packet)
                            server.send_report(idle_mouse_packet)
                        print("Keyboard and mouse released.")
                else:
                    controller = KeyboardController(kbd_dev, keymap_cfg["code_map"], grab=grab_enabled)
                    with active_lock:
                        active_controller["ref"] = controller

                    def on_state_change(state, packet, _actions):
                        latest_payload["gamepad"] = state.to_report_payload()
                        if not server.send_report(packet):
                            controller.stop()

                    gc.collect()
                    try:
                        controller.run(on_state_change)
                    finally:
                        with active_lock:
                            active_controller["ref"] = None
                        latest_payload["gamepad"] = idle_gamepad
                        if server.is_connected():
                            server.send_report(idle_gamepad_packet)
                        print("Keyboard released.")

                if stop_requested.is_set():
                    break
                if not server.is_connected():
                    if args.standby:
                        capture_wanted.clear()
                    print("INPUT_STATE:WAITING")
                    break
                capture_wanted.clear()
                print("INPUT_STATE:STANDBY")
                print("Keyboard & mouse returned to PC (Standby — Bluetooth still connected).")
    finally:
        if mirror is not None:
            mirror.stop()
        server.stop()

    return 0


def _cmd_init(args):
    run_init_wizard(
        configure_bluez=not args.skip_bluez,
        install_missing_deps=not args.no_install_deps,
    )
    return 0


def _cmd_devices(args):
    from btplay.devices import discover_keyboards, discover_mice

    keyboards, perm_denied = discover_keyboards(include_all=args.all)
    mice, mouse_perm_denied = discover_mice(include_all=False)
    cfg = load_config()
    saved_kbd_id = cfg.get("device_by_id", "")
    saved_kbd_path = cfg.get("device_path", "")
    saved_mouse_id = cfg.get("mouse_by_id", "")
    saved_mouse_path = cfg.get("mouse_path", "")

    if not keyboards and not mice:
        if perm_denied or mouse_perm_denied:
            print("Permission denied reading /dev/input/event*. Run: sudo btplay devices", file=sys.stderr)
            return 1
        print("No input devices found.")
        return 0

    if keyboards:
        print("Keyboards:")
        for idx, kb in enumerate(keyboards, start=1):
            is_saved = (saved_kbd_id and kb.by_id == saved_kbd_id) or (saved_kbd_path and kb.path == saved_kbd_path)
            marker = "*" if is_saved else " "
            by_id_text = f" | {kb.by_id}" if kb.by_id else ""
            print(f" {marker} {idx}. [{kb.bus_type:<9}] {kb.name} ({kb.path}{by_id_text})")

    if mice and not args.all:
        print("\nMice / Pointing devices:")
        for idx, mouse in enumerate(mice, start=1):
            is_saved = (saved_mouse_id and mouse.by_id == saved_mouse_id) or (
                saved_mouse_path and mouse.path == saved_mouse_path
            )
            marker = "*" if is_saved else " "
            by_id_text = f" | {mouse.by_id}" if mouse.by_id else ""
            print(f" {marker} {idx}. [{mouse.bus_type:<9}] {mouse.name} ({mouse.path}{by_id_text})")

    return 0


def _cmd_presets(args):
    cfg = load_config()
    active_preset = cfg.get("preset", "default")

    if args.presets_cmd == "list":
        print("Built-in presets:")
        for spec in list_presets():
            marker = "*" if spec["name"] == active_preset else " "
            print(f" {marker} {spec['name']:<12} [{spec['mode']:<7}] - {spec['description']}")
        custom = [name for name in list_custom_profiles() if name not in PRESETS]
        if custom:
            print("\nCustom profiles:")
            for name in custom:
                marker = "*" if name == active_preset else " "
                print(f" {marker} {name}")
        return 0

    if args.presets_cmd == "show":
        target = args.name or active_preset
        data = resolve_keymap(preset_or_profile=target, cfg=cfg)
        _print_controls(
            data["bindings"],
            title=f"Preset '{data['preset_name']}'",
            mode=data.get("mode", "gamepad"),
        )
        return 0

    if args.presets_cmd == "use":
        data = resolve_keymap(preset_or_profile=args.name, cfg=cfg)
        cfg["preset"] = data["preset_name"]
        cfg["device_name"] = data.get("default_device_name") or default_bt_name(cfg["preset"])
        save_config(cfg)
        print(f"Active preset set to '{cfg['preset']}' (Bluetooth name: '{cfg['device_name']}').")
        return 0

    if args.presets_cmd == "export":
        data = resolve_keymap(preset_or_profile=args.name, cfg=cfg)
        payload = {
            "mode": data.get("mode", "gamepad"),
            "device_name": data.get("default_device_name") or default_bt_name(data["preset_name"]),
            "bindings": data["bindings"],
        }
        out_path = os.path.abspath(args.output)
        with open(out_path, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, indent=2)
            handle.write("\n")
        print(f"Exported '{data['preset_name']}' to {out_path}")
        return 0

    if args.presets_cmd == "import":
        in_path = os.path.realpath(args.file)
        if not os.path.isfile(in_path):
            raise FileNotFoundError(f"Keymap file not found: {args.file}")
        with open(in_path, "r", encoding="utf-8") as handle:
            raw = json.load(handle)
        parsed = parse_keymap_data(raw)
        dev_name = str(raw.get("device_name") or default_bt_name(args.name))
        saved_path = save_custom_profile(
            args.name,
            parsed["bindings"],
            device_name=dev_name,
            mode=parsed["mode"],
        )
        print(f"Imported profile '{args.name}' to {saved_path}")
        return 0

    return 1


def _cmd_bluez(args):
    if args.bluez_cmd == "status":
        status = get_bluez_status()
        print(f"BlueZ service      : {'active' if status['service_active'] else 'inactive'}")
        print(f"HID mode           : {'enabled (--noplugin=input)' if status['configured'] else 'disabled (default)'}")
        print(f"Drop-in path       : {status['dropin_file']}")
        return 0

    if os.geteuid() != 0:
        print(f"Root privileges required. Run with: sudo btplay bluez {args.bluez_cmd}", file=sys.stderr)
        return 1

    if args.bluez_cmd == "setup":
        enable_gamepad_mode()
        print("BlueZ configured for BTPlay HID mode (--noplugin=input).")
        return 0

    if args.bluez_cmd == "restore":
        restore_normal_mode()
        print("BlueZ restored to default configuration.")
        return 0

    if args.bluez_cmd == "forget":
        from btplay.bt_hid import remove_bonded_devices

        removed = remove_bonded_devices(mac_address=args.mac)
        if removed:
            print(f"Removed Bluetooth pairings: {', '.join(removed)}")
        else:
            print("No paired phone devices found to remove.")
        return 0

    return 1


def _cmd_display(args):
    mirror = DisplayMirror(
        screen_off=not args.keep_screen_on,
        fullscreen=args.fullscreen,
        audio=not args.no_audio,
        control=args.control,
        max_fps=args.max_fps,
        bit_rate=args.bit_rate,
        serial=args.serial,
        max_size=args.max_size,
        video_codec=args.video_codec,
        on_log=print,
    )
    mirror.start()
    try:
        return mirror.wait()
    finally:
        mirror.stop()


def _emit_worker_line(line):
    sys.stdout.write(line + "\n")
    sys.stdout.flush()


def _cmd_worker():
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(line_buffering=True)
    if os.geteuid() != 0:
        print("Root privileges required for worker.", file=sys.stderr)
        return 1

    from btplay.bt_hid import remove_bonded_devices
    from btplay.devices import validate_device_path

    pkg_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    child_env = os.environ.copy()
    existing_pp = child_env.get("PYTHONPATH", "")
    child_env["PYTHONPATH"] = f"{pkg_root}:{existing_pp}" if existing_pp else pkg_root

    active_proc = None
    proc_lock = threading.Lock()

    def stop_active_proc():
        nonlocal active_proc
        with proc_lock:
            proc = active_proc
        if proc is None or proc.poll() is not None:
            return
        try:
            if proc.stdin:
                proc.stdin.write("STOP\n")
                proc.stdin.flush()
        except OSError:
            pass
        try:
            proc.wait(timeout=3.0)
        except subprocess.TimeoutExpired:
            proc.terminate()
            try:
                proc.wait(timeout=1.5)
            except subprocess.TimeoutExpired:
                proc.kill()

    def stream_child(proc):
        nonlocal active_proc
        rc = 1
        try:
            for line in proc.stdout:
                sys.stdout.write(line)
                sys.stdout.flush()
            rc = proc.wait()
        except Exception as exc:
            _emit_worker_line(f"Worker child error: {exc}")
        finally:
            with proc_lock:
                if active_proc is proc:
                    active_proc = None
            _emit_worker_line(f"WORKER_EVENT:SESSION_DONE:{rc}")

    _emit_worker_line("WORKER_EVENT:READY")
    try:
        while True:
            raw = sys.stdin.readline()
            if not raw:
                break
            line = raw.strip()
            if not line:
                continue
            try:
                req = json.loads(line)
            except json.JSONDecodeError:
                _emit_worker_line("WORKER_EVENT:TASK_DONE:1")
                continue
            if not isinstance(req, dict):
                _emit_worker_line("WORKER_EVENT:TASK_DONE:1")
                continue
            cmd = req.get("cmd")

            if cmd == "quit":
                break
            if cmd in ("capture", "release", "stop_session"):
                with proc_lock:
                    proc = active_proc
                if proc is not None and proc.poll() is None and proc.stdin is not None:
                    token = {
                        "capture": "CAPTURE\n",
                        "release": "RELEASE\n",
                        "stop_session": "STOP\n",
                    }[cmd]
                    try:
                        proc.stdin.write(token)
                        proc.stdin.flush()
                    except OSError:
                        pass
                continue
            if cmd in ("bluez_setup", "bluez_restore", "bluez_forget"):
                with proc_lock:
                    busy = active_proc is not None and active_proc.poll() is None
                if busy:
                    _emit_worker_line("Cannot change BlueZ while session is running.")
                    _emit_worker_line("WORKER_EVENT:TASK_DONE:1")
                    continue
                rc = 0
                try:
                    if cmd == "bluez_setup":
                        enable_gamepad_mode()
                        _emit_worker_line("BlueZ configured for BTPlay HID mode (--noplugin=input).")
                    elif cmd == "bluez_restore":
                        restore_normal_mode()
                        _emit_worker_line("Restored BlueZ default configuration.")
                    else:
                        removed = remove_bonded_devices()
                        if removed:
                            _emit_worker_line(f"Removed Bluetooth pairings: {', '.join(removed)}")
                        else:
                            _emit_worker_line("No paired phone devices found to remove.")
                except Exception as exc:
                    _emit_worker_line(f"Error: {exc}")
                    rc = 1
                _emit_worker_line(f"WORKER_EVENT:TASK_DONE:{rc}")
                continue
            if cmd == "start":
                with proc_lock:
                    busy = active_proc is not None and active_proc.poll() is None
                if busy:
                    _emit_worker_line("Session already running.")
                    continue
                try:
                    preset = validate_profile_name(str(req.get("preset") or "default"))
                    child_cmd = [
                        sys.executable,
                        "-m",
                        "btplay",
                        "start",
                        "--preset",
                        preset,
                        "--stdin-stop",
                        "--auto-setup",
                    ]
                    dev = req.get("device")
                    if dev:
                        child_cmd.extend(["--device", validate_device_path(str(dev))])
                    mouse = req.get("mouse")
                    if mouse:
                        child_cmd.extend(["--mouse", validate_device_path(str(mouse))])
                    if not bool(req.get("grab", True)):
                        child_cmd.append("--no-grab")
                    if bool(req.get("standby", True)):
                        child_cmd.append("--standby")
                    proc = subprocess.Popen(
                        child_cmd,
                        stdin=subprocess.PIPE,
                        stdout=subprocess.PIPE,
                        stderr=subprocess.STDOUT,
                        text=True,
                        bufsize=1,
                        env=child_env,
                    )
                    with proc_lock:
                        active_proc = proc
                    threading.Thread(target=stream_child, args=(proc,), daemon=True).start()
                except Exception as exc:
                    _emit_worker_line(f"Failed to start BT session: {exc}")
                    _emit_worker_line("WORKER_EVENT:SESSION_DONE:1")
                continue
    finally:
        stop_active_proc()
    return 0


def build_parser():
    parser = argparse.ArgumentParser(
        prog="btplay",
        description="Bluetooth HID Gamepad/Keyboard+Mouse + USB screen & audio mirror",
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    subparsers = parser.add_subparsers(dest="command")

    start_p = subparsers.add_parser("start", help="Start the Bluetooth HID server")
    start_p.add_argument("-d", "--device", default=None, help="Keyboard input device path (e.g. /dev/input/event6)")
    start_p.add_argument("-m", "--mouse", default=None, help="Mouse input device path for kbm presets (e.g. /dev/input/event5)")
    start_p.add_argument("--pick", action="store_true", help="Interactively choose input devices before starting")
    start_p.add_argument("-p", "--preset", default=None, help="Preset or custom profile name")
    start_p.add_argument("-k", "--keymap", default=None, help="Path to a custom JSON keymap file")
    start_p.add_argument("-n", "--name", default=None, help="Advertised Bluetooth device name")
    start_p.add_argument("--no-grab", action="store_true", help="Do not exclusively grab input events")
    start_p.add_argument("--standby", action="store_true", help="Wait in standby on BT connect until input capture is started")
    start_p.add_argument("--auto-setup", action="store_true", help="Configure BlueZ without prompting")
    start_p.add_argument("--fresh", action="store_true", help="Remove stale paired phone bonds before advertising")
    start_p.add_argument("--no-install-deps", action="store_true", help="Skip automatic dependency installation")
    start_p.add_argument("--display", action="store_true", help="Mirror Android screen and audio over USB via scrcpy")
    start_p.add_argument("--keep-screen-on", action="store_true", help="Keep phone screen on when using --display")
    start_p.add_argument("--fullscreen", action="store_true", help="Start USB display mirror in fullscreen")
    start_p.add_argument("--no-audio", action="store_true", help="Disable audio forwarding in USB display mirror")
    start_p.add_argument("--max-fps", type=int, default=None, help="Limit USB display mirror frame rate")
    start_p.add_argument("--bit-rate", default=None, help="Video bit rate for USB display mirror (e.g. 16M)")
    start_p.add_argument("--max-size", type=int, default=None, help="Cap USB display max resolution dimension (e.g. 1280, 1920)")
    start_p.add_argument("--video-codec", default=None, help="Video codec for USB display (h264, h265)")
    start_p.add_argument("--serial", default=None, help="Specific ADB USB device serial")
    start_p.add_argument("--stdin-stop", action="store_true", help=argparse.SUPPRESS)

    init_p = subparsers.add_parser("init", help="Run interactive first-time setup wizard")
    init_p.add_argument("--skip-bluez", action="store_true", help="Skip BlueZ configuration step")
    init_p.add_argument("--no-install-deps", action="store_true", help="Skip dependency install prompt")

    dev_p = subparsers.add_parser("devices", help="List detected keyboard and mouse input devices")
    dev_p.add_argument("--all", action="store_true", help="Show all evdev input devices")

    presets_p = subparsers.add_parser("presets", help="Manage presets and custom profiles")
    presets_sub = presets_p.add_subparsers(dest="presets_cmd", required=True)
    presets_sub.add_parser("list", help="List available presets and custom profiles")
    show_p = presets_sub.add_parser("show", help="Show bindings/mode for a preset or profile")
    show_p.add_argument("name", nargs="?", default=None, help="Preset or profile name")
    use_p = presets_sub.add_parser("use", help="Set the default preset or profile")
    use_p.add_argument("name", help="Preset or profile name")
    export_p = presets_sub.add_parser("export", help="Export a preset or profile to a JSON file")
    export_p.add_argument("name", help="Preset or profile name")
    export_p.add_argument("output", help="Output JSON file path")
    import_p = presets_sub.add_parser("import", help="Import a JSON keymap as a custom profile")
    import_p.add_argument("name", help="Custom profile name")
    import_p.add_argument("file", help="Source JSON file path")

    bluez_p = subparsers.add_parser("bluez", help="Manage BlueZ --noplugin=input configuration")
    bluez_sub = bluez_p.add_subparsers(dest="bluez_cmd", required=True)
    bluez_sub.add_parser("status", help="Show current BlueZ configuration status")
    bluez_sub.add_parser("setup", help="Enable BlueZ HID mode (--noplugin=input)")
    bluez_sub.add_parser("restore", help="Restore BlueZ default configuration")
    forget_p = bluez_sub.add_parser("forget", help="Remove stale paired phone bonds from BlueZ")
    forget_p.add_argument("mac", nargs="?", default=None, help="Optional Bluetooth MAC address")

    disp_p = subparsers.add_parser("display", help="Mirror Android screen and audio over USB via scrcpy")
    disp_p.add_argument("--keep-screen-on", action="store_true", help="Keep phone screen on instead of turning it off")
    disp_p.add_argument("--fullscreen", action="store_true", help="Start mirror window in fullscreen")
    disp_p.add_argument("--no-audio", action="store_true", help="Disable audio forwarding")
    disp_p.add_argument("--control", action="store_true", help="Allow direct scrcpy window mouse/keyboard control")
    disp_p.add_argument("--max-fps", type=int, default=None, help="Limit display frame rate")
    disp_p.add_argument("--bit-rate", default=None, help="Video bit rate (e.g. 16M)")
    disp_p.add_argument("--max-size", type=int, default=None, help="Cap max resolution dimension (e.g. 1280, 1920)")
    disp_p.add_argument("--video-codec", default=None, help="Video codec (h264, h265)")
    disp_p.add_argument("--serial", default=None, help="Specific ADB USB device serial")

    subparsers.add_parser("doctor", help="Check dependencies, BlueZ status, and run HID self-test")
    subparsers.add_parser("gui", help="Launch the BTPlay desktop app")
    subparsers.add_parser("_worker", help=argparse.SUPPRESS)

    return parser


def main(argv=None):
    _disable_core_dumps()
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command is None:
        parser.print_help()
        return 0

    try:
        if args.command == "start":
            return _cmd_start(args)
        if args.command == "init":
            return _cmd_init(args)
        if args.command == "devices":
            return _cmd_devices(args)
        if args.command == "presets":
            return _cmd_presets(args)
        if args.command == "bluez":
            return _cmd_bluez(args)
        if args.command == "display":
            return _cmd_display(args)
        if args.command == "doctor":
            return run_doctor()
        if args.command == "gui":
            from btplay.gui import launch_gui

            return launch_gui()
        if args.command == "_worker":
            return _cmd_worker()
    except KeyboardInterrupt:
        print("\nInterrupted.")
        return 130
    except Exception as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    return 0
