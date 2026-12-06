import os
import shutil
import subprocess
import sys
import threading
import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from btplay.bluez_setup import get_bluez_status
from btplay.config import (
    list_custom_profiles,
    load_config,
    resolve_keymap,
    save_config,
)
from btplay.companion import discover_companion_devices, validate_pairing_code
from btplay.devices import discover_keyboards, discover_mice
from btplay.display import (
    connect_wifi_device,
    detect_wifi_band,
    find_scrcpy_binary,
    get_scrcpy_version,
    pair_wifi_device,
)
from btplay.presets import PRESETS, default_bt_name, list_presets

CSS_BYTES = b"""
textview.btplay-log,
textview.btplay-log text {
    font-family: monospace;
    font-size: 10pt;
    background-color: #16181d;
    color: #e6edf3;
}
textview.btplay-log {
    padding: 8px;
}
.btplay-status-pill {
    padding: 3px 10px;
    border-radius: 999px;
    font-weight: bold;
    font-size: 9pt;
    background-color: rgba(128, 128, 128, 0.2);
}
"""


def _ellipsize_combo(combo):
    for cell in combo.get_cells():
        if isinstance(cell, Gtk.CellRendererText):
            cell.set_property("ellipsize", Pango.EllipsizeMode.END)
            cell.set_property("max-width-chars", 34)


def _resolve_cli_exec():
    if os.path.isfile("/usr/local/bin/btplay") and os.access("/usr/local/bin/btplay", os.X_OK):
        return ["/usr/local/bin/btplay"]
    exe = shutil.which("btplay")
    if exe:
        return [exe]
    main_script = os.path.join(os.path.dirname(os.path.abspath(__file__)), "__main__.py")
    return [sys.executable, main_script]


def _build_start_command(
    preset,
    kbd_path,
    mouse_path,
    grab,
    auto_setup,
    display_enabled,
    screen_off,
    audio,
    fullscreen,
    max_fps,
    bit_rate,
    serial,
    max_size="",
    video_codec="",
    wifi_target="",
    tuning="auto",
    display_source="scrcpy",
    companion_code="",
    companion_target="",
):
    cmd = [*_resolve_cli_exec(), "start", "--preset", preset, "--stdin-stop"]
    if kbd_path:
        cmd.extend(["--device", kbd_path])
    if mouse_path:
        cmd.extend(["--mouse", mouse_path])
    if not grab:
        cmd.append("--no-grab")
    if auto_setup:
        cmd.append("--auto-setup")
    if display_enabled:
        if display_source == "companion":
            cmd.extend(["--companion", "--code", str(companion_code)])
            if companion_target:
                cmd.extend(["--target", str(companion_target)])
            if not audio:
                cmd.append("--no-audio")
            if fullscreen:
                cmd.append("--fullscreen")
            if tuning and tuning != "auto":
                cmd.extend(["--tuning", str(tuning)])
            return cmd
        cmd.append("--display")
        if not screen_off:
            cmd.append("--keep-screen-on")
        if not audio:
            cmd.append("--no-audio")
        if fullscreen:
            cmd.append("--fullscreen")
        if max_fps:
            cmd.extend(["--max-fps", str(max_fps)])
        if bit_rate:
            cmd.extend(["--bit-rate", str(bit_rate)])
        if max_size:
            cmd.extend(["--max-size", str(max_size)])
        if video_codec:
            cmd.extend(["--video-codec", str(video_codec)])
        if wifi_target:
            cmd.extend(["--wifi", str(wifi_target)])
        if tuning and tuning != "auto":
            cmd.extend(["--tuning", str(tuning)])
        if serial:
            cmd.extend(["--serial", str(serial)])
    return cmd


def _wrap_privileged(cmd):
    if os.geteuid() == 0:
        return cmd
    pkexec_bin = shutil.which("pkexec")
    if pkexec_bin:
        return [pkexec_bin, *cmd]
    return ["sudo", *cmd]


class BTPlayWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="BTPlay")
        self.set_default_size(780, 760)
        self.set_border_width(12)
        self.set_icon_name("btplay")
        local_icon = os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "assets",
            "btplay.svg",
        )
        if os.path.isfile(local_icon):
            try:
                self.set_icon_from_file(local_icon)
            except GLib.Error:
                pass

        self._proc = None
        self._proc_lock = threading.Lock()
        self._suppress_save = False
        self._preset_entries = []
        self._kbd_entries = []
        self._mouse_entries = []

        self._apply_css()
        self._build_header()
        self._build_body()
        self._load_initial_state()
        self.connect("delete-event", self._on_delete_event)

    def _apply_css(self):
        provider = Gtk.CssProvider()
        provider.load_from_data(CSS_BYTES)
        screen = Gdk.Screen.get_default()
        if screen is not None:
            Gtk.StyleContext.add_provider_for_screen(
                screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
            )

    def _build_header(self):
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title("BTPlay")
        self._header = header

        self._status_label = Gtk.Label(label="Stopped")
        self._status_label.get_style_context().add_class("btplay-status-pill")
        header.pack_start(self._status_label)

        doctor_btn = Gtk.Button(label="Doctor")
        doctor_btn.connect("clicked", self._on_doctor_clicked)
        header.pack_end(doctor_btn)

        self.set_titlebar(header)

    def _build_body(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.add(root)

        top_box = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        root.pack_start(top_box, False, False, 0)

        preset_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        top_box.pack_start(preset_col, True, True, 0)

        preset_title = Gtk.Label(label="Preset Profile", xalign=0)
        preset_col.pack_start(preset_title, False, False, 0)

        self._preset_combo = Gtk.ComboBoxText()
        self._preset_combo.connect("changed", self._on_preset_changed)
        preset_col.pack_start(self._preset_combo, False, False, 0)

        self._preset_desc_label = Gtk.Label(xalign=0)
        self._preset_desc_label.set_line_wrap(True)
        preset_col.pack_start(self._preset_desc_label, False, False, 0)

        self._start_btn = Gtk.Button(label="Start")
        self._start_btn.set_size_request(130, 48)
        self._start_btn.get_style_context().add_class("suggested-action")
        self._start_btn.connect("clicked", self._on_start_stop_clicked)
        top_box.pack_end(self._start_btn, False, False, 0)

        self._settings_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=10)
        root.pack_start(self._settings_box, False, False, 0)

        columns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=12)
        columns.set_homogeneous(True)
        self._settings_box.pack_start(columns, False, False, 0)

        input_frame = Gtk.Frame(label=" Input Devices ")
        columns.pack_start(input_frame, True, True, 0)
        input_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        input_box.set_border_width(10)
        input_frame.add(input_box)

        kbd_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        input_box.pack_start(kbd_row, False, False, 0)
        kbd_row.pack_start(Gtk.Label(label="Keyboard:", xalign=0), False, False, 0)
        self._kbd_combo = Gtk.ComboBoxText()
        _ellipsize_combo(self._kbd_combo)
        self._kbd_combo.connect("changed", self._on_setting_changed)
        kbd_row.pack_start(self._kbd_combo, True, True, 0)

        mouse_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        input_box.pack_start(mouse_row, False, False, 0)
        self._mouse_title = Gtk.Label(label="Mouse:", xalign=0)
        mouse_row.pack_start(self._mouse_title, False, False, 0)
        self._mouse_combo = Gtk.ComboBoxText()
        _ellipsize_combo(self._mouse_combo)
        self._mouse_combo.connect("changed", self._on_setting_changed)
        mouse_row.pack_start(self._mouse_combo, True, True, 0)

        refresh_btn = Gtk.Button(label="Refresh Devices")
        refresh_btn.connect("clicked", self._on_refresh_devices_clicked)
        input_box.pack_start(refresh_btn, False, False, 0)

        self._grab_check = Gtk.CheckButton(label="Grab keyboard/mouse exclusively while connected")
        self._grab_check.connect("toggled", self._on_setting_changed)
        input_box.pack_start(self._grab_check, False, False, 0)

        self._auto_bluez_check = Gtk.CheckButton(label="Auto-configure BlueZ (--noplugin=input) on start")
        self._auto_bluez_check.connect("toggled", self._on_setting_changed)
        input_box.pack_start(self._auto_bluez_check, False, False, 0)

        display_frame = Gtk.Frame(label=" Display & Audio Mirror (USB / Wi-Fi) ")
        columns.pack_start(display_frame, True, True, 0)
        display_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        display_box.set_border_width(10)
        display_frame.add(display_box)

        self._display_check = Gtk.CheckButton(label="Mirror phone screen & audio (Auto USB -> Wi-Fi)")
        self._display_check.connect("toggled", self._on_display_toggled)
        display_box.pack_start(self._display_check, False, False, 0)

        self._display_opts_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        display_box.pack_start(self._display_opts_box, False, False, 0)

        source_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._display_opts_box.pack_start(source_row, False, False, 0)
        source_row.pack_start(Gtk.Label(label="Mode:", xalign=0), False, False, 0)
        self._source_combo = Gtk.ComboBoxText()
        self._source_combo.append("scrcpy", "ADB / scrcpy (USB or Wireless Debugging)")
        self._source_combo.append("companion", "BTPlay Companion App (6-digit code)")
        self._source_combo.connect("changed", self._on_display_toggled)
        source_row.pack_start(self._source_combo, True, True, 0)

        self._comp_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._display_opts_box.pack_start(self._comp_box, False, False, 0)

        comp_code_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._comp_box.pack_start(comp_code_row, False, False, 0)
        comp_code_row.pack_start(Gtk.Label(label="6-Digit Code:", xalign=0), False, False, 0)
        self._comp_code_entry = Gtk.Entry()
        self._comp_code_entry.set_placeholder_text("Enter code from Android app")
        self._comp_code_entry.set_max_length(6)
        comp_code_row.pack_start(self._comp_code_entry, True, True, 0)

        comp_ip_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._comp_box.pack_start(comp_ip_row, False, False, 0)
        comp_ip_row.pack_start(Gtk.Label(label="Phone IP:", xalign=0), False, False, 0)
        self._comp_target_entry = Gtk.Entry()
        self._comp_target_entry.set_placeholder_text("Auto mDNS or ip:port")
        self._comp_target_entry.connect("changed", self._on_setting_changed)
        comp_ip_row.pack_start(self._comp_target_entry, True, True, 0)
        find_comp_btn = Gtk.Button(label="Find Phone")
        find_comp_btn.connect("clicked", self._on_find_companion_clicked)
        comp_ip_row.pack_end(find_comp_btn, False, False, 0)

        self._scrcpy_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self._display_opts_box.pack_start(self._scrcpy_box, False, False, 0)

        self._screen_off_check = Gtk.CheckButton(label="Keep phone screen off (--turn-screen-off)")
        self._screen_off_check.connect("toggled", self._on_setting_changed)
        self._scrcpy_box.pack_start(self._screen_off_check, False, False, 0)

        self._audio_check = Gtk.CheckButton(label="Forward stereo audio")
        self._audio_check.connect("toggled", self._on_setting_changed)
        self._display_opts_box.pack_start(self._audio_check, False, False, 0)

        self._fullscreen_check = Gtk.CheckButton(label="Start mirror window in fullscreen")
        self._fullscreen_check.connect("toggled", self._on_setting_changed)
        self._display_opts_box.pack_start(self._fullscreen_check, False, False, 0)

        rate_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._scrcpy_box.pack_start(rate_row, False, False, 0)
        rate_row.pack_start(Gtk.Label(label="Max FPS:", xalign=0), False, False, 0)
        self._fps_combo = Gtk.ComboBoxText()
        for val in ("Native", "60", "90", "120"):
            self._fps_combo.append(val, val)
        self._fps_combo.connect("changed", self._on_setting_changed)
        rate_row.pack_start(self._fps_combo, True, True, 0)

        rate_row.pack_start(Gtk.Label(label="Bit-rate:", xalign=0), False, False, 0)
        self._bitrate_combo = Gtk.ComboBoxText()
        for val in ("Auto", "8M", "16M", "24M"):
            self._bitrate_combo.append(val, val)
        self._bitrate_combo.connect("changed", self._on_setting_changed)
        rate_row.pack_start(self._bitrate_combo, True, True, 0)

        tune_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._scrcpy_box.pack_start(tune_row, False, False, 0)
        tune_row.pack_start(Gtk.Label(label="Max Size:", xalign=0), False, False, 0)
        self._maxsize_combo = Gtk.ComboBoxText()
        for val in ("Native", "1920", "1280", "1024"):
            self._maxsize_combo.append(val, val)
        self._maxsize_combo.connect("changed", self._on_setting_changed)
        tune_row.pack_start(self._maxsize_combo, True, True, 0)

        tune_row.pack_start(Gtk.Label(label="Codec:", xalign=0), False, False, 0)
        self._codec_combo = Gtk.ComboBoxText()
        for val in ("Auto", "h264", "h265"):
            self._codec_combo.append(val, val)
        self._codec_combo.connect("changed", self._on_setting_changed)
        tune_row.pack_start(self._codec_combo, True, True, 0)

        profile_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._display_opts_box.pack_start(profile_row, False, False, 0)
        profile_row.pack_start(Gtk.Label(label="Quality Profile:", xalign=0), False, False, 0)
        self._tuning_combo = Gtk.ComboBoxText()
        self._tuning_combo.append("auto", "Auto (USB / Wi-Fi Band)")
        self._tuning_combo.append("usb", "USB Ultra (Native, 16M)")
        self._tuning_combo.append("wifi_5ghz", "Wi-Fi 5 GHz Smooth (1600p, 8M)")
        self._tuning_combo.append("wifi_24ghz", "Wi-Fi 2.4 GHz Coexist (1024p, 3M H.265)")
        self._tuning_combo.connect("changed", self._on_setting_changed)
        profile_row.pack_start(self._tuning_combo, True, True, 0)

        wifi_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        self._scrcpy_box.pack_start(wifi_row, False, False, 0)
        wifi_row.pack_start(Gtk.Label(label="Wi-Fi IP:", xalign=0), False, False, 0)
        self._wifi_entry = Gtk.Entry()
        self._wifi_entry.set_placeholder_text("Auto mDNS or ip:port")
        self._wifi_entry.connect("changed", self._on_setting_changed)
        wifi_row.pack_start(self._wifi_entry, True, True, 0)
        pair_wifi_btn = Gtk.Button(label="Pair Wi-Fi...")
        pair_wifi_btn.connect("clicked", self._on_pair_wifi_clicked)
        wifi_row.pack_end(pair_wifi_btn, False, False, 0)

        serial_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self._scrcpy_box.pack_start(serial_row, False, False, 0)
        serial_row.pack_start(Gtk.Label(label="ADB Serial:", xalign=0), False, False, 0)
        self._serial_entry = Gtk.Entry()
        self._serial_entry.set_placeholder_text("Auto (USB or Wi-Fi)")
        self._serial_entry.connect("changed", self._on_setting_changed)
        serial_row.pack_start(self._serial_entry, True, True, 0)

        self._scrcpy_hint_label = Gtk.Label(xalign=0)
        self._scrcpy_hint_label.set_line_wrap(True)
        display_box.pack_start(self._scrcpy_hint_label, False, False, 0)

        bluez_frame = Gtk.Frame(label=" BlueZ System Service ")
        self._settings_box.pack_start(bluez_frame, False, False, 0)
        bluez_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bluez_row.set_border_width(8)
        bluez_frame.add(bluez_row)

        self._bluez_label = Gtk.Label(xalign=0)
        bluez_row.pack_start(self._bluez_label, True, True, 0)

        self._bluez_setup_btn = Gtk.Button(label="Enable HID Mode")
        self._bluez_setup_btn.connect("clicked", lambda _w: self._run_bluez_action("setup"))
        bluez_row.pack_end(self._bluez_setup_btn, False, False, 0)

        self._bluez_restore_btn = Gtk.Button(label="Restore Normal BT")
        self._bluez_restore_btn.connect("clicked", lambda _w: self._run_bluez_action("restore"))
        bluez_row.pack_end(self._bluez_restore_btn, False, False, 0)

        log_frame = Gtk.Frame(label=" Terminal Logs ")
        root.pack_start(log_frame, True, True, 0)
        log_outer = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        log_outer.set_border_width(8)
        log_frame.add(log_outer)

        log_toolbar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=6)
        log_outer.pack_start(log_toolbar, False, False, 0)
        self._log_info_label = Gtk.Label(label="Ready. Pick a preset and click Start.", xalign=0)
        log_toolbar.pack_start(self._log_info_label, True, True, 0)
        clear_btn = Gtk.Button(label="Clear Logs")
        clear_btn.connect("clicked", lambda _w: self._log_buffer.set_text(""))
        log_toolbar.pack_end(clear_btn, False, False, 0)

        scrolled = Gtk.ScrolledWindow()
        scrolled.set_policy(Gtk.PolicyType.AUTOMATIC, Gtk.PolicyType.AUTOMATIC)
        scrolled.set_min_content_height(210)
        log_outer.pack_start(scrolled, True, True, 0)

        self._log_view = Gtk.TextView()
        self._log_view.set_editable(False)
        self._log_view.set_cursor_visible(False)
        self._log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self._log_view.get_style_context().add_class("btplay-log")
        self._log_buffer = self._log_view.get_buffer()
        scrolled.add(self._log_view)

    def _load_initial_state(self):
        self._suppress_save = True
        try:
            cfg = load_config()
            self._populate_presets(cfg.get("preset", "default"))
            self._populate_devices(cfg)
            self._grab_check.set_active(cfg.get("grab", True))
            self._auto_bluez_check.set_active(cfg.get("auto_setup", True))
            self._display_check.set_active(cfg.get("display_enabled", False))
            self._screen_off_check.set_active(cfg.get("display_screen_off", True))
            self._audio_check.set_active(cfg.get("display_audio", True))
            self._fullscreen_check.set_active(cfg.get("display_fullscreen", False))
            self._fps_combo.set_active_id(cfg.get("display_max_fps") or "Native")
            if self._fps_combo.get_active_id() is None:
                self._fps_combo.set_active_id("Native")
            self._bitrate_combo.set_active_id(cfg.get("display_bit_rate") or "Auto")
            if self._bitrate_combo.get_active_id() is None:
                self._bitrate_combo.set_active_id("Auto")
            self._maxsize_combo.set_active_id(cfg.get("display_max_size") or "Native")
            if self._maxsize_combo.get_active_id() is None:
                self._maxsize_combo.set_active_id("Native")
            self._codec_combo.set_active_id(cfg.get("display_video_codec") or "Auto")
            if self._codec_combo.get_active_id() is None:
                self._codec_combo.set_active_id("Auto")
            self._tuning_combo.set_active_id(cfg.get("display_tuning") or "auto")
            if self._tuning_combo.get_active_id() is None:
                self._tuning_combo.set_active_id("auto")
            self._source_combo.set_active_id(cfg.get("display_source") or "scrcpy")
            if self._source_combo.get_active_id() is None:
                self._source_combo.set_active_id("scrcpy")
            self._comp_target_entry.set_text(cfg.get("companion_target", ""))
            self._wifi_entry.set_text(cfg.get("display_wifi_target", ""))
            self._serial_entry.set_text(cfg.get("display_serial", ""))
            self._sync_mode_sensitivity()
            self._refresh_bluez_status()
            self._refresh_scrcpy_status()
        finally:
            self._suppress_save = False

    def _populate_presets(self, active_preset):
        self._preset_combo.remove_all()
        self._preset_entries = []
        for spec in list_presets():
            self._preset_entries.append(spec["name"])
            self._preset_combo.append(
                spec["name"],
                f"{spec['label']} — {spec['default_name']}",
            )
        for name in list_custom_profiles():
            if name not in PRESETS:
                bt_name = default_bt_name(name)
                self._preset_entries.append(name)
                self._preset_combo.append(name, f"{name} (Custom) — {bt_name}")
        if active_preset in self._preset_entries:
            self._preset_combo.set_active_id(active_preset)
        elif self._preset_entries:
            self._preset_combo.set_active(0)

    def _populate_devices(self, cfg=None):
        active_cfg = cfg if cfg is not None else load_config()
        self._kbd_combo.remove_all()
        self._mouse_combo.remove_all()
        self._kbd_entries = []
        self._mouse_entries = []

        self._kbd_combo.append("", "Auto-detect external keyboard")
        keyboards, perm_kbd = discover_keyboards(include_all=False)
        selected_kbd = ""
        for kb in keyboards:
            label = f"[{kb.bus_type}] {kb.name} ({kb.path})"
            self._kbd_combo.append(kb.path, label)
            self._kbd_entries.append(kb)
            if (active_cfg.get("device_by_id") and kb.by_id == active_cfg["device_by_id"]) or (
                active_cfg.get("device_path") and kb.path == active_cfg["device_path"]
            ):
                selected_kbd = kb.path
        if not selected_kbd:
            for kb in keyboards:
                if kb.is_external:
                    selected_kbd = kb.path
                    break
        self._kbd_combo.set_active_id(selected_kbd)

        self._mouse_combo.append("", "Auto-detect external USB mouse")
        mice, perm_mouse = discover_mice(include_all=False)
        selected_mouse = ""
        for mouse in mice:
            label = f"[{mouse.bus_type}] {mouse.name} ({mouse.path})"
            self._mouse_combo.append(mouse.path, label)
            self._mouse_entries.append(mouse)
            if (active_cfg.get("mouse_by_id") and mouse.by_id == active_cfg["mouse_by_id"]) or (
                active_cfg.get("mouse_path") and mouse.path == active_cfg["mouse_path"]
            ):
                selected_mouse = mouse.path
        if not selected_mouse:
            for mouse in mice:
                if mouse.is_external:
                    selected_mouse = mouse.path
                    break
        self._mouse_combo.set_active_id(selected_mouse)

        if perm_kbd or perm_mouse:
            self._append_log("Note: Run 'btplay doctor' or click Start if device details need root access.")

    def _active_preset_info(self):
        preset_id = self._preset_combo.get_active_id() or "default"
        try:
            data = resolve_keymap(preset_or_profile=preset_id)
            mode = data.get("mode", "gamepad")
            bt_name = data.get("default_device_name") or default_bt_name(preset_id)
            desc = (
                PRESETS[preset_id]["description"]
                if preset_id in PRESETS
                else f"Custom profile ({len(data['bindings'])} bindings)"
            )
            return preset_id, mode, bt_name, desc
        except Exception as exc:
            return preset_id, "gamepad", default_bt_name(preset_id), str(exc)

    def _sync_mode_sensitivity(self):
        preset_id, mode, bt_name, desc = self._active_preset_info()
        mode_text = "Keyboard + Mouse" if mode == "kbm" else "Gamepad"
        self._header.set_subtitle(f"{bt_name} · {mode_text}")
        self._preset_desc_label.set_text(f"Bluetooth Name: {bt_name}  |  {desc}")

        is_kbm = mode == "kbm"
        self._mouse_combo.set_sensitive(is_kbm)
        self._mouse_title.set_sensitive(is_kbm)
        self._display_opts_box.set_sensitive(self._display_check.get_active())
        is_companion = (self._source_combo.get_active_id() or "scrcpy") == "companion"
        self._comp_box.set_visible(is_companion)
        self._scrcpy_box.set_visible(not is_companion)

    def _refresh_bluez_status(self):
        status = get_bluez_status()
        svc = "active" if status["service_active"] else "inactive"
        if status["configured"]:
            self._bluez_label.set_text(f"BlueZ service: {svc} | HID mode: Enabled (--noplugin=input)")
        else:
            self._bluez_label.set_text(f"BlueZ service: {svc} | HID mode: Disabled (default laptop mode)")

    def _refresh_scrcpy_status(self):
        scrcpy_bin = find_scrcpy_binary()
        band = detect_wifi_band()
        if not scrcpy_bin:
            self._scrcpy_hint_label.set_text("scrcpy not found. Run './install.sh' to enable USB/Wi-Fi display & audio.")
            return
        ver = get_scrcpy_version(scrcpy_bin)
        if ver and ver >= (2, 0):
            self._scrcpy_hint_label.set_text(
                f"Ready: scrcpy {ver[0]}.{ver[1]} ({scrcpy_bin}) | Laptop Wi-Fi: {band}"
            )
        elif ver:
            self._scrcpy_hint_label.set_text(
                f"scrcpy {ver[0]}.{ver[1]} installed (video only). Re-run './install.sh' for audio."
            )
        else:
            self._scrcpy_hint_label.set_text(f"scrcpy ready ({scrcpy_bin}).")

    def _save_current_settings(self):
        if self._suppress_save:
            return
        preset_id, _, bt_name, _ = self._active_preset_info()
        kbd_path = self._kbd_combo.get_active_id() or ""
        mouse_path = self._mouse_combo.get_active_id() or ""

        kbd_match = next((k for k in self._kbd_entries if k.path == kbd_path), None)
        mouse_match = next((m for m in self._mouse_entries if m.path == mouse_path), None)

        fps_val = self._fps_combo.get_active_id() or "Native"
        bitrate_val = self._bitrate_combo.get_active_id() or "Auto"
        maxsize_val = self._maxsize_combo.get_active_id() or "Native"
        codec_val = self._codec_combo.get_active_id() or "Auto"

        cfg = load_config()
        cfg.update(
            {
                "preset": preset_id,
                "device_name": bt_name,
                "device_path": kbd_path,
                "device_by_id": kbd_match.by_id if kbd_match else "",
                "device_name_match": kbd_match.name if kbd_match else "",
                "mouse_path": mouse_path,
                "mouse_by_id": mouse_match.by_id if mouse_match else "",
                "mouse_name_match": mouse_match.name if mouse_match else "",
                "grab": self._grab_check.get_active(),
                "auto_setup": self._auto_bluez_check.get_active(),
                "display_enabled": self._display_check.get_active(),
                "display_screen_off": self._screen_off_check.get_active(),
                "display_audio": self._audio_check.get_active(),
                "display_fullscreen": self._fullscreen_check.get_active(),
                "display_max_fps": "" if fps_val == "Native" else fps_val,
                "display_bit_rate": "" if bitrate_val == "Auto" else bitrate_val,
                "display_max_size": "" if maxsize_val == "Native" else maxsize_val,
                "display_video_codec": "" if codec_val == "Auto" else codec_val,
                "display_tuning": self._tuning_combo.get_active_id() or "auto",
                "display_source": self._source_combo.get_active_id() or "scrcpy",
                "companion_target": self._comp_target_entry.get_text().strip(),
                "display_wifi_target": self._wifi_entry.get_text().strip(),
                "display_serial": self._serial_entry.get_text().strip(),
            }
        )
        save_config(cfg)

    def _on_preset_changed(self, _widget):
        self._sync_mode_sensitivity()
        self._save_current_settings()

    def _on_display_toggled(self, _widget):
        self._sync_mode_sensitivity()
        self._save_current_settings()

    def _on_setting_changed(self, _widget):
        self._save_current_settings()

    def _on_refresh_devices_clicked(self, _widget):
        self._suppress_save = True
        try:
            self._populate_devices()
            self._refresh_bluez_status()
            self._refresh_scrcpy_status()
        finally:
            self._suppress_save = False
        self._append_log("Refreshed input devices and system status.")

    def _append_log(self, text):
        end_iter = self._log_buffer.get_end_iter()
        self._log_buffer.insert(end_iter, text.rstrip("\n") + "\n")
        mark = self._log_buffer.create_mark(None, self._log_buffer.get_end_iter(), False)
        self._log_view.scroll_to_mark(mark, 0.0, False, 0.0, 0.0)
        self._log_buffer.delete_mark(mark)

        lower = text.lower()
        if "advertising '" in lower:
            self._status_label.set_text("Advertising")
            self._log_info_label.set_text("Waiting for Bluetooth device to pair or connect...")
        elif "device connected (" in lower:
            self._status_label.set_text("Connected")
            self._log_info_label.set_text(text.strip())
        elif "device disconnected" in lower or "released." in lower:
            if self._proc is not None:
                self._status_label.set_text("Advertising")
                self._log_info_label.set_text("Disconnected. Waiting for reconnection...")

    def _set_running_ui(self, running):
        self._settings_box.set_sensitive(not running)
        self._preset_combo.set_sensitive(not running)
        ctx = self._start_btn.get_style_context()
        if running:
            self._start_btn.set_label("Stop")
            ctx.remove_class("suggested-action")
            ctx.add_class("destructive-action")
            self._status_label.set_text("Starting...")
        else:
            self._start_btn.set_label("Start")
            ctx.remove_class("destructive-action")
            ctx.add_class("suggested-action")
            self._status_label.set_text("Stopped")
            self._log_info_label.set_text("Stopped.")

    def _on_start_stop_clicked(self, _widget):
        with self._proc_lock:
            is_running = self._proc is not None and self._proc.poll() is None
        if is_running:
            self._stop_session()
        else:
            self._start_session()

    def _start_session(self):
        self._save_current_settings()
        preset_id, mode, bt_name, _ = self._active_preset_info()
        kbd_path = self._kbd_combo.get_active_id() or ""
        mouse_path = (self._mouse_combo.get_active_id() or "") if mode == "kbm" else ""
        fps_val = self._fps_combo.get_active_id() or "Native"
        bitrate_val = self._bitrate_combo.get_active_id() or "Auto"
        maxsize_val = self._maxsize_combo.get_active_id() or "Native"
        codec_val = self._codec_combo.get_active_id() or "Auto"
        display_source = self._source_combo.get_active_id() or "scrcpy"
        comp_code = self._comp_code_entry.get_text().strip()

        if self._display_check.get_active() and display_source == "companion":
            try:
                comp_code = validate_pairing_code(comp_code)
            except ValueError as exc:
                self._append_log(f"Error: {exc}")
                return

        inner_cmd = _build_start_command(
            preset=preset_id,
            kbd_path=kbd_path,
            mouse_path=mouse_path,
            grab=self._grab_check.get_active(),
            auto_setup=self._auto_bluez_check.get_active(),
            display_enabled=self._display_check.get_active(),
            screen_off=self._screen_off_check.get_active(),
            audio=self._audio_check.get_active(),
            fullscreen=self._fullscreen_check.get_active(),
            max_fps="" if fps_val == "Native" else fps_val,
            bit_rate="" if bitrate_val == "Auto" else bitrate_val,
            serial=self._serial_entry.get_text().strip(),
            max_size="" if maxsize_val == "Native" else maxsize_val,
            video_codec="" if codec_val == "Auto" else codec_val,
            wifi_target=self._wifi_entry.get_text().strip(),
            tuning=self._tuning_combo.get_active_id() or "auto",
            display_source=display_source,
            companion_code=comp_code,
            companion_target=self._comp_target_entry.get_text().strip(),
        )
        cmd = _wrap_privileged(inner_cmd)
        self._append_log(f"Launching {bt_name} ({preset_id})...")
        self._set_running_ui(True)

        try:
            proc = subprocess.Popen(
                cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except OSError as exc:
            self._append_log(f"Failed to launch session: {exc}")
            self._set_running_ui(False)
            return

        with self._proc_lock:
            self._proc = proc

        threading.Thread(target=self._stream_process_output, args=(proc,), daemon=True).start()

    def _stream_process_output(self, proc):
        try:
            if proc.stdout is not None:
                for line in proc.stdout:
                    GLib.idle_add(self._append_log, line.rstrip("\n"))
        except OSError:
            pass
        code = proc.wait()
        GLib.idle_add(self._on_session_exited, proc, code)

    def _on_session_exited(self, proc, code):
        with self._proc_lock:
            if self._proc is proc:
                self._proc = None
        self._set_running_ui(False)
        self._refresh_bluez_status()
        if code in (126, 127):
            self._append_log("Authentication canceled or pkexec denied.")
        elif code not in (0, -15, 130):
            self._append_log(f"Session exited with code {code}.")
        return False

    def _stop_session(self):
        with self._proc_lock:
            proc = self._proc
        if proc is None:
            return
        self._append_log("Stopping BTPlay session...")
        if proc.stdin is not None:
            try:
                proc.stdin.write("STOP\n")
                proc.stdin.flush()
                proc.stdin.close()
            except OSError:
                pass

    def _run_bluez_action(self, action):
        cmd = _wrap_privileged([*_resolve_cli_exec(), "bluez", action])
        self._append_log(f"Running BlueZ {action}...")

        def worker():
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            output = (res.stdout or "") + (res.stderr or "")
            for line in output.splitlines():
                if line.strip():
                    GLib.idle_add(self._append_log, line)
            GLib.idle_add(self._refresh_bluez_status)

        threading.Thread(target=worker, daemon=True).start()

    def _on_find_companion_clicked(self, _widget):
        self._append_log("Scanning Wi-Fi for BTPlay Companion app...")

        def worker():
            found = discover_companion_devices()
            if not found:
                GLib.idle_add(
                    self._append_log,
                    "No BTPlay Companion found via mDNS. Tap Start in the Android app or type IP:Port manually.",
                )
                return
            name, target = found[0]
            GLib.idle_add(self._comp_target_entry.set_text, target)
            GLib.idle_add(self._append_log, f"Found '{name}' at {target}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_pair_wifi_clicked(self, _widget):
        dialog = Gtk.Dialog(
            title="Pair / Connect Android Wi-Fi",
            transient_for=self,
            flags=0,
        )
        dialog.add_buttons(
            Gtk.STOCK_CANCEL,
            Gtk.ResponseType.CANCEL,
            Gtk.STOCK_OK,
            Gtk.ResponseType.OK,
        )
        dialog.set_default_size(380, 180)
        box = dialog.get_content_area()
        box.set_spacing(8)
        box.set_border_width(12)

        hint = Gtk.Label(
            label="Android: Developer Options -> Wireless debugging -> Pair device with pairing code.\n"
            "Leave Pairing Code empty to connect directly to IP:Port.",
            xalign=0,
        )
        hint.set_line_wrap(True)
        box.pack_start(hint, False, False, 0)

        addr_entry = Gtk.Entry()
        addr_entry.set_placeholder_text("IP:Port (e.g. 192.168.1.25:37123)")
        existing = self._wifi_entry.get_text().strip()
        if existing:
            addr_entry.set_text(existing)
        box.pack_start(addr_entry, False, False, 0)

        code_entry = Gtk.Entry()
        code_entry.set_placeholder_text("6-digit Pairing Code (optional for direct connect)")
        box.pack_start(code_entry, False, False, 0)

        dialog.show_all()
        response = dialog.run()
        addr = addr_entry.get_text().strip()
        code = code_entry.get_text().strip()
        dialog.destroy()

        if response != Gtk.ResponseType.OK or not addr:
            return

        def worker():
            try:
                if code:
                    msg, connected_target = pair_wifi_device(addr, code)
                    GLib.idle_add(self._append_log, msg)
                    if connected_target:
                        GLib.idle_add(self._wifi_entry.set_text, connected_target)
                        GLib.idle_add(
                            self._append_log,
                            f"Connected wirelessly and saved target: {connected_target}",
                        )
                    else:
                        GLib.idle_add(
                            self._append_log,
                            "Paired! Now enter the Wireless Debugging IP:Port (or leave blank for Auto mDNS).",
                        )
                else:
                    target, msg = connect_wifi_device(addr)
                    GLib.idle_add(self._wifi_entry.set_text, target)
                    GLib.idle_add(self._append_log, f"{msg} (saved {target})")
            except Exception as exc:
                GLib.idle_add(self._append_log, f"Wi-Fi setup error: {exc}")

        threading.Thread(target=worker, daemon=True).start()

    def _on_doctor_clicked(self, _widget):
        cmd = [*_resolve_cli_exec(), "doctor"]

        def worker():
            res = subprocess.run(cmd, capture_output=True, text=True, check=False)
            output = (res.stdout or "") + (res.stderr or "")
            for line in output.splitlines():
                GLib.idle_add(self._append_log, line)

        threading.Thread(target=worker, daemon=True).start()

    def _on_delete_event(self, _widget, _event):
        self._stop_session()
        return False


class BTPlayApplication(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="dev.btplay.app")

    def do_activate(self):
        win = self.get_active_window()
        if win is None:
            win = BTPlayWindow(self)
        win.show_all()
        win.present()


def launch_gui():
    if not os.environ.get("DISPLAY") and not os.environ.get("WAYLAND_DISPLAY"):
        raise RuntimeError(
            "No graphical display detected (DISPLAY/WAYLAND_DISPLAY not set). Use the btplay CLI."
        )
    app = BTPlayApplication()
    return app.run(None)
