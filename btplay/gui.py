import json
import os
import shutil
import subprocess
import sys
import threading
import time

import gi

gi.require_version("Gdk", "3.0")
gi.require_version("Gtk", "3.0")
from gi.repository import Gdk, GLib, Gtk, Pango

from btplay.bluez_setup import get_bluez_status
from btplay.bt_hid import list_bonded_phones
from btplay.config import list_custom_profiles, load_config, resolve_keymap, save_config
from btplay.devices import discover_keyboards, discover_mice
from btplay.display import check_adb_usb_device, find_scrcpy_binary, get_scrcpy_version
from btplay.presets import PRESETS, default_bt_name


APP_CSS = """
window {
    background-color: @theme_bg_color;
}
.hero-card {
    background-color: @theme_base_color;
    border: 1px solid alpha(@theme_fg_color, 0.14);
    border-radius: 12px;
    padding: 16px 20px;
}
.panel-card {
    background-color: @theme_base_color;
    border: 1px solid alpha(@theme_fg_color, 0.12);
    border-radius: 10px;
    padding: 16px 18px;
}
.card-title {
    font-weight: 700;
    font-size: 1.02em;
}
.hero-title {
    font-weight: 700;
    font-size: 1.12em;
}
.dim-note {
    font-size: 0.9em;
    opacity: 0.72;
}
.pill {
    border-radius: 999px;
    padding: 4px 12px;
    font-size: 0.85em;
    font-weight: 700;
}
.pill-ready {
    background-color: alpha(#2ec27e, 0.18);
    color: #26a269;
    border: 1px solid alpha(#2ec27e, 0.45);
}
.pill-active {
    background-color: alpha(#3584e4, 0.18);
    color: #1c71d8;
    border: 1px solid alpha(#3584e4, 0.45);
}
.pill-warn {
    background-color: alpha(#e5a50a, 0.18);
    color: #b5835a;
    border: 1px solid alpha(#e5a50a, 0.45);
}
.pill-error {
    background-color: alpha(#e01b24, 0.18);
    color: #c01c28;
    border: 1px solid alpha(#e01b24, 0.45);
}
.pill-muted {
    background-color: alpha(@theme_fg_color, 0.08);
    color: alpha(@theme_fg_color, 0.78);
    border: 1px solid alpha(@theme_fg_color, 0.16);
}
.usb-banner-ok {
    background-color: alpha(#2ec27e, 0.12);
    border: 1px solid alpha(#2ec27e, 0.35);
    border-radius: 8px;
    padding: 8px 12px;
}
.usb-banner-warn {
    background-color: alpha(#e5a50a, 0.12);
    border: 1px solid alpha(#e5a50a, 0.35);
    border-radius: 8px;
    padding: 8px 12px;
}
.usb-banner-muted {
    background-color: alpha(@theme_fg_color, 0.05);
    border: 1px solid alpha(@theme_fg_color, 0.12);
    border-radius: 8px;
    padding: 8px 12px;
}
.log-frame {
    border: 1px solid alpha(@theme_fg_color, 0.14);
    border-radius: 10px;
}
.log-view, .log-view text {
    background-color: #13161b;
    color: #dce3ec;
    font-family: monospace;
    font-size: 0.9em;
}
button.start-btn {
    border-radius: 8px;
    padding: 8px 18px;
    font-weight: 700;
}
"""


def _cli_executable():
    btplay_bin = shutil.which("btplay")
    if btplay_bin:
        return [btplay_bin]
    return [sys.executable, "-m", "btplay"]


def _wrap_privileged(command, euid=None, pkexec_bin=None, sudo_bin=None):
    if euid is None:
        euid = os.geteuid()
    if euid == 0:
        return list(command)
    pkexec = shutil.which("pkexec") if pkexec_bin is None else pkexec_bin
    if pkexec:
        return [pkexec] + list(command)
    sudo = shutil.which("sudo") if sudo_bin is None else sudo_bin
    if sudo:
        return [sudo] + list(command)
    return list(command)


def _append_display_flags(
    cmd,
    display_screen_off=True,
    display_audio=True,
    display_fullscreen=False,
    display_max_fps=60,
    display_bit_rate="8M",
    display_max_size=0,
    display_video_codec="h264",
    display_serial=None,
):
    if not display_screen_off:
        cmd.append("--keep-screen-on")
    if not display_audio:
        cmd.append("--no-audio")
    if display_fullscreen:
        cmd.append("--fullscreen")
    if display_max_fps is not None and int(display_max_fps) > 0:
        cmd.extend(["--max-fps", str(int(display_max_fps))])
    if display_bit_rate:
        cmd.extend(["--bit-rate", str(display_bit_rate)])
    if display_max_size is not None and int(display_max_size) > 0:
        cmd.extend(["--max-size", str(int(display_max_size))])
    if display_video_codec:
        cmd.extend(["--video-codec", str(display_video_codec)])
    if display_serial:
        cmd.extend(["--serial", str(display_serial)])


def _build_display_command(
    display_screen_off=True,
    display_audio=True,
    display_fullscreen=False,
    display_max_fps=60,
    display_bit_rate="8M",
    display_max_size=0,
    display_video_codec="h264",
    display_serial=None,
):
    cmd = _cli_executable() + ["display"]
    if not display_screen_off:
        cmd.append("--control")
    _append_display_flags(
        cmd,
        display_screen_off=display_screen_off,
        display_audio=display_audio,
        display_fullscreen=display_fullscreen,
        display_max_fps=display_max_fps,
        display_bit_rate=display_bit_rate,
        display_max_size=display_max_size,
        display_video_codec=display_video_codec,
        display_serial=display_serial,
    )
    return cmd


def _build_start_command(
    preset="default",
    keyboard=None,
    mouse=None,
    grab=True,
    auto_setup=True,
    standby=True,
):
    cmd = _cli_executable() + [
        "start",
        "--preset",
        preset,
        "--stdin-stop",
    ]
    if keyboard:
        cmd.extend(["--device", keyboard])
    if mouse:
        cmd.extend(["--mouse", mouse])
    if not grab:
        cmd.append("--no-grab")
    if standby:
        cmd.append("--standby")
    if auto_setup:
        cmd.append("--auto-setup")
    return cmd


def _ellipsize_combo(combo, max_chars=30):
    combo.set_hexpand(True)
    for cell in combo.get_cells():
        if isinstance(cell, Gtk.CellRendererText):
            cell.set_property("ellipsize", Pango.EllipsizeMode.END)
            cell.set_property("max-width-chars", max_chars)


def _apply_css():
    screen = Gdk.Screen.get_default()
    if screen is None:
        return
    provider = Gtk.CssProvider()
    provider.load_from_data(APP_CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(
        screen,
        provider,
        Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
    )


def _set_style_classes(widget, active_class, all_classes):
    ctx = widget.get_style_context()
    for name in all_classes:
        ctx.remove_class(name)
    if active_class:
        ctx.add_class(active_class)


class BTPlayWindow(Gtk.ApplicationWindow):
    def __init__(self, app):
        super().__init__(application=app, title="BTPlay")
        self.set_default_size(960, 710)
        self.set_position(Gtk.WindowPosition.CENTER)

        self._worker_proc = None
        self._worker_ready = False
        self._pending_worker_action = None
        self._bt_running = False
        self._screen_proc = None
        self._input_state = "IDLE"
        self._busy_task = False
        self._refresh_inflight = False
        self._usb_check_inflight = False
        self._updating_ui = False
        self._config = load_config()
        self._keyboard_entries = []
        self._mouse_entries = []
        self._preset_entries = []

        self._build_headerbar()
        self._build_ui()
        self._load_config_into_widgets()
        self.connect("delete-event", self._on_delete_event)
        GLib.idle_add(self._initial_refresh)
        GLib.timeout_add(4000, self._poll_usb_status)

    def _build_headerbar(self):
        header = Gtk.HeaderBar()
        header.set_show_close_button(True)
        header.set_title("BTPlay")
        header.set_subtitle("Step 1: Connect Bluetooth · Step 2: Launch USB Screen or Send Input")

        self.status_pill = Gtk.Label(label="Checking...")
        self.status_pill.get_style_context().add_class("pill")
        self.status_pill.get_style_context().add_class("pill-muted")
        header.pack_start(self.status_pill)

        self.doctor_btn = Gtk.Button(label="Doctor")
        self.doctor_btn.set_tooltip_text("Run system diagnostics")
        self.doctor_btn.connect("clicked", self._on_doctor_clicked)
        header.pack_end(self.doctor_btn)

        self.refresh_btn = Gtk.Button.new_from_icon_name(
            "view-refresh-symbolic", Gtk.IconSize.BUTTON
        )
        self.refresh_btn.set_tooltip_text("Refresh devices, Bluetooth, and USB")
        self.refresh_btn.connect("clicked", self._on_refresh_clicked)
        header.pack_end(self.refresh_btn)

        self.set_titlebar(header)

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=14)
        root.set_border_width(16)
        self.add(root)

        root.pack_start(self._build_hero_card(), False, False, 0)

        columns = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        columns.set_homogeneous(True)
        columns.pack_start(self._build_input_card(), True, True, 0)
        columns.pack_start(self._build_display_card(), True, True, 0)
        root.pack_start(columns, False, False, 0)

        root.pack_start(self._build_log_section(), True, True, 0)

    def _build_hero_card(self):
        card = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        card.get_style_context().add_class("hero-card")

        preset_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        preset_col.set_hexpand(True)

        title_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        title = Gtk.Label(label="Game Profile")
        title.get_style_context().add_class("hero-title")
        title.set_xalign(0)
        title_row.pack_start(title, False, False, 0)

        self.profile_meta_label = Gtk.Label(label="KBM · BTPlay")
        self.profile_meta_label.get_style_context().add_class("pill")
        self.profile_meta_label.get_style_context().add_class("pill-muted")
        title_row.pack_start(self.profile_meta_label, False, False, 0)
        preset_col.pack_start(title_row, False, False, 0)

        self.preset_combo = Gtk.ComboBoxText()
        _ellipsize_combo(self.preset_combo, max_chars=44)
        self.preset_combo.connect("changed", self._on_preset_changed)
        preset_col.pack_start(self.preset_combo, False, False, 0)

        self.profile_hint_label = Gtk.Label(label="")
        self.profile_hint_label.get_style_context().add_class("dim-note")
        self.profile_hint_label.set_xalign(0)
        self.profile_hint_label.set_ellipsize(Pango.EllipsizeMode.END)
        preset_col.pack_start(self.profile_hint_label, False, False, 0)

        card.pack_start(preset_col, True, True, 0)

        action_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        action_col.set_valign(Gtk.Align.CENTER)

        btn_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)

        self.capture_btn = Gtk.Button(label="Send Input -> Phone")
        self.capture_btn.set_size_request(165, 42)
        self.capture_btn.get_style_context().add_class("start-btn")
        self.capture_btn.connect("clicked", self._on_capture_toggle_clicked)
        self.capture_btn.set_no_show_all(True)
        self.capture_btn.hide()
        btn_row.pack_start(self.capture_btn, False, False, 0)

        self.start_btn = Gtk.Button(label="Start BT")
        self.start_btn.set_size_request(145, 42)
        self.start_btn.get_style_context().add_class("suggested-action")
        self.start_btn.get_style_context().add_class("start-btn")
        self.start_btn.connect("clicked", self._on_start_stop_clicked)
        btn_row.pack_start(self.start_btn, False, False, 0)

        action_col.pack_start(btn_row, False, False, 0)

        self.session_hint_label = Gtk.Label(label="Step 1: Turn on Bluetooth first")
        self.session_hint_label.set_xalign(1)
        self.session_hint_label.get_style_context().add_class("dim-note")
        action_col.pack_start(self.session_hint_label, False, False, 0)

        card.pack_end(action_col, False, False, 0)
        return card

    def _build_input_card(self):
        self.input_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.input_card.get_style_context().add_class("panel-card")

        title = Gtk.Label(label="1. Bluetooth HID Input")
        title.get_style_context().add_class("card-title")
        title.set_xalign(0)
        self.input_card.pack_start(title, False, False, 0)

        grid = Gtk.Grid(row_spacing=10, column_spacing=10)

        kb_lbl = Gtk.Label(label="Keyboard")
        kb_lbl.set_xalign(0)
        kb_lbl.set_width_chars(9)
        self.keyboard_combo = Gtk.ComboBoxText()
        _ellipsize_combo(self.keyboard_combo, max_chars=28)
        self.keyboard_combo.connect("changed", self._on_setting_changed)
        grid.attach(kb_lbl, 0, 0, 1, 1)
        grid.attach(self.keyboard_combo, 1, 0, 1, 1)

        self.mouse_lbl = Gtk.Label(label="Mouse")
        self.mouse_lbl.set_xalign(0)
        self.mouse_lbl.set_width_chars(9)
        self.mouse_combo = Gtk.ComboBoxText()
        _ellipsize_combo(self.mouse_combo, max_chars=28)
        self.mouse_combo.connect("changed", self._on_setting_changed)
        grid.attach(self.mouse_lbl, 0, 1, 1, 1)
        grid.attach(self.mouse_combo, 1, 1, 1, 1)

        self.input_card.pack_start(grid, False, False, 0)

        self.standby_check = Gtk.CheckButton(
            label="Wait in Standby on BT pair (don't grab keyboard right away)"
        )
        self.standby_check.set_active(True)
        self.standby_check.connect("toggled", self._on_setting_changed)
        self.input_card.pack_start(self.standby_check, False, False, 0)

        self.grab_check = Gtk.CheckButton(
            label="Exclusive input capture (Pause or RightCtrl+Esc releases)"
        )
        self.grab_check.set_active(True)
        self.grab_check.connect("toggled", self._on_setting_changed)
        self.input_card.pack_start(self.grab_check, False, False, 0)

        sep = Gtk.Separator(orientation=Gtk.Orientation.HORIZONTAL)
        self.input_card.pack_start(sep, False, False, 2)

        bt_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        bt_lbl = Gtk.Label(label="BlueZ Input Plugin")
        bt_lbl.set_xalign(0)
        bt_row.pack_start(bt_lbl, False, False, 0)
        self.bluez_status_label = Gtk.Label(label="Checking...")
        self.bluez_status_label.set_xalign(0)
        self.bluez_status_label.get_style_context().add_class("dim-note")
        bt_row.pack_end(self.bluez_status_label, False, False, 0)
        self.input_card.pack_start(bt_row, False, False, 0)

        self.bonded_label = Gtk.Label(label="Bonded phones: checking...")
        self.bonded_label.set_xalign(0)
        self.bonded_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.bonded_label.get_style_context().add_class("dim-note")
        self.input_card.pack_start(self.bonded_label, False, False, 0)

        bt_actions = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.bluez_fix_btn = Gtk.Button(label="Enable Gaming Mode")
        self.bluez_fix_btn.connect("clicked", self._on_bluez_setup_clicked)
        self.bluez_restore_btn = Gtk.Button(label="Restore")
        self.bluez_restore_btn.connect("clicked", self._on_bluez_restore_clicked)
        self.bluez_forget_btn = Gtk.Button(label="Reset Pairings")
        self.bluez_forget_btn.connect("clicked", self._on_bluez_forget_clicked)
        bt_actions.pack_start(self.bluez_fix_btn, False, False, 0)
        bt_actions.pack_start(self.bluez_restore_btn, False, False, 0)
        bt_actions.pack_start(self.bluez_forget_btn, False, False, 0)
        self.input_card.pack_end(bt_actions, False, False, 0)

        return self.input_card

    def _build_display_card(self):
        self.display_card = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        self.display_card.get_style_context().add_class("panel-card")

        header_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=10)
        title_col = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=2)
        title = Gtk.Label(label="2. USB Screen & Audio (After BT)")
        title.get_style_context().add_class("card-title")
        title.set_xalign(0)
        self.display_subtitle = Gtk.Label(
            label="Unlocks once Bluetooth is connected"
        )
        self.display_subtitle.get_style_context().add_class("dim-note")
        self.display_subtitle.set_xalign(0)
        title_col.pack_start(title, False, False, 0)
        title_col.pack_start(self.display_subtitle, False, False, 0)
        header_row.pack_start(title_col, True, True, 0)

        self.screen_btn = Gtk.Button(label="Connect BT First")
        self.screen_btn.set_valign(Gtk.Align.CENTER)
        self.screen_btn.set_size_request(150, 36)
        self.screen_btn.connect("clicked", self._on_screen_toggle_clicked)
        header_row.pack_end(self.screen_btn, False, False, 0)
        self.display_card.pack_start(header_row, False, False, 0)

        self.usb_banner = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        self.usb_banner.get_style_context().add_class("usb-banner-muted")
        self.usb_status_label = Gtk.Label(label="USB check pending...")
        self.usb_status_label.set_xalign(0)
        self.usb_status_label.set_ellipsize(Pango.EllipsizeMode.END)
        self.usb_banner.pack_start(self.usb_status_label, True, True, 0)
        self.display_card.pack_start(self.usb_banner, False, False, 0)

        self.display_options_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)

        toggles = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=14)
        self.screen_off_check = Gtk.CheckButton(label="Phone screen off (no touch)")
        self.screen_off_check.set_active(True)
        self.screen_off_check.connect("toggled", self._on_setting_changed)

        self.audio_check = Gtk.CheckButton(label="USB audio")
        self.audio_check.set_active(True)
        self.audio_check.connect("toggled", self._on_setting_changed)

        self.fullscreen_check = Gtk.CheckButton(label="Fullscreen")
        self.fullscreen_check.set_active(False)
        self.fullscreen_check.connect("toggled", self._on_setting_changed)

        toggles.pack_start(self.screen_off_check, False, False, 0)
        toggles.pack_start(self.audio_check, False, False, 0)
        toggles.pack_start(self.fullscreen_check, False, False, 0)
        self.display_options_box.pack_start(toggles, False, False, 0)

        expander = Gtk.Expander(label="Video Quality")
        adv_grid = Gtk.Grid(row_spacing=8, column_spacing=10)
        adv_grid.set_margin_top(8)

        fps_lbl = Gtk.Label(label="Max FPS")
        fps_lbl.set_xalign(0)
        self.fps_combo = Gtk.ComboBoxText()
        for val, label in [("0", "Uncapped"), ("60", "60 fps"), ("90", "90 fps"), ("120", "120 fps")]:
            self.fps_combo.append(val, label)
        self.fps_combo.set_active_id("60")
        self.fps_combo.connect("changed", self._on_setting_changed)

        br_lbl = Gtk.Label(label="Bitrate")
        br_lbl.set_xalign(0)
        self.bitrate_combo = Gtk.ComboBoxText()
        for val, label in [("4M", "4 Mbps"), ("8M", "8 Mbps"), ("12M", "12 Mbps"), ("16M", "16 Mbps"), ("20M", "20 Mbps")]:
            self.bitrate_combo.append(val, label)
        self.bitrate_combo.set_active_id("8M")
        self.bitrate_combo.connect("changed", self._on_setting_changed)

        size_lbl = Gtk.Label(label="Resolution")
        size_lbl.set_xalign(0)
        self.size_combo = Gtk.ComboBoxText()
        for val, label in [("0", "Native"), ("1600", "1600px"), ("1280", "1280px"), ("1024", "1024px")]:
            self.size_combo.append(val, label)
        self.size_combo.set_active_id("0")
        self.size_combo.connect("changed", self._on_setting_changed)

        codec_lbl = Gtk.Label(label="Codec")
        codec_lbl.set_xalign(0)
        self.codec_combo = Gtk.ComboBoxText()
        for val, label in [("h264", "H.264 (Lowest latency)"), ("h265", "H.265 / HEVC")]:
            self.codec_combo.append(val, label)
        self.codec_combo.set_active_id("h264")
        self.codec_combo.connect("changed", self._on_setting_changed)

        adv_grid.attach(fps_lbl, 0, 0, 1, 1)
        adv_grid.attach(self.fps_combo, 1, 0, 1, 1)
        adv_grid.attach(br_lbl, 2, 0, 1, 1)
        adv_grid.attach(self.bitrate_combo, 3, 0, 1, 1)
        adv_grid.attach(size_lbl, 0, 1, 1, 1)
        adv_grid.attach(self.size_combo, 1, 1, 1, 1)
        adv_grid.attach(codec_lbl, 2, 1, 1, 1)
        adv_grid.attach(self.codec_combo, 3, 1, 1, 1)

        expander.add(adv_grid)
        self.display_options_box.pack_start(expander, False, False, 0)
        self.display_card.pack_start(self.display_options_box, False, False, 0)

        return self.display_card

    def _build_log_section(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)

        bar = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        lbl = Gtk.Label(label="Session Console")
        lbl.get_style_context().add_class("card-title")
        lbl.set_xalign(0)
        bar.pack_start(lbl, False, False, 0)

        clear_btn = Gtk.Button(label="Clear")
        clear_btn.set_relief(Gtk.ReliefStyle.NONE)
        clear_btn.connect("clicked", self._on_clear_logs_clicked)
        bar.pack_end(clear_btn, False, False, 0)
        box.pack_start(bar, False, False, 0)

        frame = Gtk.Frame()
        frame.get_style_context().add_class("log-frame")
        frame.set_shadow_type(Gtk.ShadowType.NONE)

        scroller = Gtk.ScrolledWindow()
        scroller.set_min_content_height(185)
        scroller.set_vexpand(True)

        self.log_view = Gtk.TextView()
        self.log_view.set_editable(False)
        self.log_view.set_cursor_visible(False)
        self.log_view.set_wrap_mode(Gtk.WrapMode.WORD_CHAR)
        self.log_view.set_left_margin(10)
        self.log_view.set_right_margin(10)
        self.log_view.set_top_margin(8)
        self.log_view.set_bottom_margin(8)
        self.log_view.get_style_context().add_class("log-view")
        self.log_buffer = self.log_view.get_buffer()
        scroller.add(self.log_view)
        frame.add(scroller)
        box.pack_start(frame, True, True, 0)
        return box

    def _append_log(self, text):
        end_iter = self.log_buffer.get_end_iter()
        self.log_buffer.insert(end_iter, text)
        mark = self.log_buffer.create_mark(None, self.log_buffer.get_end_iter(), False)
        self.log_view.scroll_to_mark(mark, 0.0, True, 0.0, 1.0)
        self.log_buffer.delete_mark(mark)
        return False

    def _set_header_pill(self, text, style_class):
        self.status_pill.set_text(text)
        _set_style_classes(
            self.status_pill,
            style_class,
            ("pill-ready", "pill-active", "pill-warn", "pill-error", "pill-muted"),
        )

    def _load_config_into_widgets(self):
        self._updating_ui = True
        try:
            self._populate_presets()
            preset = self._config.get("preset", "default")
            if preset not in [pid for pid, _ in self._preset_entries]:
                preset = "default"
            self.preset_combo.set_active_id(preset)

            self.standby_check.set_active(bool(self._config.get("standby_on_connect", True)))
            self.grab_check.set_active(bool(self._config.get("grab", True)))
            self.screen_off_check.set_active(bool(self._config.get("display_screen_off", True)))
            self.audio_check.set_active(bool(self._config.get("display_audio", True)))
            self.fullscreen_check.set_active(bool(self._config.get("display_fullscreen", False)))

            raw_fps = self._config.get("display_max_fps")
            fps = "60" if raw_fps in (None, "") else str(raw_fps)
            if not self.fps_combo.set_active_id(fps):
                self.fps_combo.set_active_id("60")
            br = str(self._config.get("display_bit_rate") or "8M")
            if not self.bitrate_combo.set_active_id(br):
                self.bitrate_combo.set_active_id("8M")
            raw_size = self._config.get("display_max_size")
            msize = "0" if raw_size in (None, "") else str(raw_size)
            if not self.size_combo.set_active_id(msize):
                self.size_combo.set_active_id("0")
            codec = str(self._config.get("display_video_codec") or "h264")
            if not self.codec_combo.set_active_id(codec):
                self.codec_combo.set_active_id("h264")
        finally:
            self._updating_ui = False

        self._update_preset_details()
        self._sync_action_sensitivity()

    def _populate_presets(self):
        current = self.preset_combo.get_active_id()
        self.preset_combo.remove_all()
        self._preset_entries = []
        for name, preset in PRESETS.items():
            label = f"{preset['label']} ({name})"
            self.preset_combo.append(name, label)
            self._preset_entries.append((name, preset))
        for profile in list_custom_profiles():
            label = f"Custom: {profile}"
            self.preset_combo.append(profile, label)
            self._preset_entries.append((profile, None))
        if current and any(pid == current for pid, _ in self._preset_entries):
            self.preset_combo.set_active_id(current)

    def _selected_preset(self):
        return self.preset_combo.get_active_id() or "default"

    def _update_preset_details(self):
        preset_name = self._selected_preset()
        mode = "gamepad"
        bt_name = default_bt_name(preset_name)
        desc = PRESETS[preset_name]["description"] if preset_name in PRESETS else ""
        try:
            keymap = resolve_keymap(preset_or_profile=preset_name, cfg=self._config)
            mode = keymap.get("mode", "gamepad")
            bt_name = keymap.get("default_device_name") or bt_name
            if not desc:
                desc = keymap.get("source", "")
        except Exception:
            pass
        mode_tag = "Keyboard + Mouse" if mode == "kbm" else "Gamepad"
        self.profile_meta_label.set_text(f"{mode_tag} · {bt_name}")
        self.profile_hint_label.set_text(desc)
        self.mouse_combo.set_sensitive(mode == "kbm" and not self._bt_running)
        self.mouse_lbl.set_opacity(1.0 if mode == "kbm" else 0.45)

    def _bt_connected(self):
        return self._bt_running and self._input_state in ("STANDBY", "ACTIVE")

    def _sync_action_sensitivity(self):
        bt_running = self._bt_running
        screen_running = self._screen_proc is not None
        busy = self._busy_task
        bt_connected = self._bt_connected()

        self.preset_combo.set_sensitive(not bt_running and not busy)
        self.keyboard_combo.set_sensitive(not bt_running and not busy)
        self.standby_check.set_sensitive(not bt_running and not busy)
        self.grab_check.set_sensitive(not bt_running and not busy)
        self.doctor_btn.set_sensitive(not bt_running and not busy)
        self.refresh_btn.set_sensitive(not busy)
        self.bluez_fix_btn.set_sensitive(not bt_running and not busy)
        self.bluez_restore_btn.set_sensitive(not bt_running and not busy)
        self.bluez_forget_btn.set_sensitive(not bt_running and not busy)
        self.start_btn.set_sensitive(not busy or bt_running)

        self.display_options_box.set_sensitive(not screen_running)

        if bt_running:
            self.start_btn.set_label("Stop BT")
            self.start_btn.get_style_context().remove_class("suggested-action")
            self.start_btn.get_style_context().add_class("destructive-action")
            self.capture_btn.show()
            if self._input_state == "ACTIVE":
                self.capture_btn.set_label("Pause Input -> PC")
                self.capture_btn.set_sensitive(True)
                self.capture_btn.get_style_context().remove_class("suggested-action")
                self.session_hint_label.set_text("Pause or RightCtrl+Esc returns to PC")
                self._set_header_pill("Input -> Phone", "pill-active")
            elif self._input_state == "STANDBY":
                self.capture_btn.set_label("Send Input -> Phone")
                self.capture_btn.set_sensitive(True)
                self.capture_btn.get_style_context().add_class("suggested-action")
                self.session_hint_label.set_text("BT paired · Keyboard stays on PC")
                self._set_header_pill("BT Connected · Standby", "pill-ready")
            else:
                self.capture_btn.set_label("Waiting for BT...")
                self.capture_btn.set_sensitive(False)
                self.capture_btn.get_style_context().remove_class("suggested-action")
                self.session_hint_label.set_text("Pair or connect from phone Bluetooth")
                self._set_header_pill("Advertising BT...", "pill-active")
        else:
            self.capture_btn.hide()
            self.start_btn.set_label("Start BT")
            self.start_btn.get_style_context().remove_class("destructive-action")
            self.start_btn.get_style_context().add_class("suggested-action")
            self.session_hint_label.set_text("Step 1: Turn on Bluetooth first")
            if self.status_pill.get_text() in (
                "Input -> Phone",
                "BT Connected · Standby",
                "Advertising BT...",
            ):
                self._set_header_pill("Bluetooth Ready", "pill-ready")

        if screen_running:
            self.screen_btn.set_label("Stop USB Screen")
            self.screen_btn.set_sensitive(True)
            self.screen_btn.get_style_context().remove_class("suggested-action")
            self.screen_btn.get_style_context().add_class("destructive-action")
            self.display_subtitle.set_text("USB scrcpy mirror is active")
        elif bt_connected:
            self.screen_btn.set_label("Start USB Screen")
            self.screen_btn.set_sensitive(True)
            self.screen_btn.get_style_context().remove_class("destructive-action")
            self.screen_btn.get_style_context().add_class("suggested-action")
            self.display_subtitle.set_text("Bluetooth connected · ready to launch scrcpy")
        else:
            self.screen_btn.set_label("Connect BT First")
            self.screen_btn.set_sensitive(False)
            self.screen_btn.get_style_context().remove_class("suggested-action")
            self.screen_btn.get_style_context().remove_class("destructive-action")
            self.display_subtitle.set_text("Step 2: Connect Bluetooth first, then launch USB screen")

        self._update_preset_details()

    def _save_widget_config(self):
        if self._updating_ui:
            return
        preset = self._selected_preset()
        self._config["preset"] = preset
        self._config["device_name"] = default_bt_name(preset)
        self._config["standby_on_connect"] = self.standby_check.get_active()

        kb_id = self.keyboard_combo.get_active_id()
        if kb_id == "__auto__":
            self._config["device_path"] = ""
            self._config["device_by_id"] = ""
            self._config["device_name_match"] = ""
        elif kb_id:
            self._config["device_path"] = kb_id
            for dev in self._keyboard_entries:
                if dev.path == kb_id:
                    self._config["device_by_id"] = dev.by_id
                    self._config["device_name_match"] = dev.name
                    break

        mouse_id = self.mouse_combo.get_active_id()
        if mouse_id == "__auto__":
            self._config["mouse_path"] = ""
            self._config["mouse_by_id"] = ""
            self._config["mouse_name_match"] = ""
        elif mouse_id:
            self._config["mouse_path"] = mouse_id
            for dev in self._mouse_entries:
                if dev.path == mouse_id:
                    self._config["mouse_by_id"] = dev.by_id
                    self._config["mouse_name_match"] = dev.name
                    break

        self._config["grab"] = self.grab_check.get_active()
        self._config["display_screen_off"] = self.screen_off_check.get_active()
        self._config["display_audio"] = self.audio_check.get_active()
        self._config["display_fullscreen"] = self.fullscreen_check.get_active()
        self._config["display_max_fps"] = self.fps_combo.get_active_id() or "60"
        self._config["display_bit_rate"] = self.bitrate_combo.get_active_id() or "8M"
        self._config["display_max_size"] = self.size_combo.get_active_id() or "0"
        self._config["display_video_codec"] = self.codec_combo.get_active_id() or "h264"
        save_config(self._config)

    def _initial_refresh(self):
        self._refresh_all_async()
        return False

    def _refresh_all_async(self):
        if self._refresh_inflight:
            return
        self._refresh_inflight = True

        def worker():
            kbs, _ = discover_keyboards()
            mice, _ = discover_mice()
            bluez = get_bluez_status()
            try:
                bonded = list_bonded_phones()
            except Exception:
                bonded = []
            usb_info = self._probe_usb_state()
            GLib.idle_add(self._apply_refresh, kbs, mice, bluez, bonded, usb_info)

        threading.Thread(target=worker, daemon=True).start()

    def _probe_usb_state(self):
        scrcpy_bin = find_scrcpy_binary()
        if not scrcpy_bin:
            return ("missing_scrcpy", "scrcpy not installed (USB mirroring unavailable)")
        ready, detail = check_adb_usb_device(self._config.get("display_serial"))
        ver = get_scrcpy_version(scrcpy_bin)
        ver_str = f"scrcpy {ver[0]}.{ver[1]}" if ver else "scrcpy"
        if ready:
            return ("ok", f"USB phone ready: {detail} ({ver_str})")
        return ("warn", f"USB: {detail}")

    def _apply_usb_info(self, usb_info):
        state, text = usb_info
        self.usb_status_label.set_text(text)
        banner_class = {
            "ok": "usb-banner-ok",
            "warn": "usb-banner-warn",
            "missing_scrcpy": "usb-banner-muted",
        }.get(state, "usb-banner-muted")
        _set_style_classes(
            self.usb_banner,
            banner_class,
            ("usb-banner-ok", "usb-banner-warn", "usb-banner-muted"),
        )

    def _poll_usb_status(self):
        if self._usb_check_inflight or self._screen_proc is not None:
            return True
        self._usb_check_inflight = True

        def worker():
            usb_info = self._probe_usb_state()
            GLib.idle_add(self._finish_usb_poll, usb_info)

        threading.Thread(target=worker, daemon=True).start()
        return True

    def _finish_usb_poll(self, usb_info):
        self._usb_check_inflight = False
        self._apply_usb_info(usb_info)
        return False

    def _apply_refresh(self, keyboards, mice, bluez, bonded, usb_info):
        self._refresh_inflight = False
        self._updating_ui = True
        try:
            self._keyboard_entries = keyboards
            prev_kb = self.keyboard_combo.get_active_id() or self._config.get("device_path")
            self.keyboard_combo.remove_all()
            self.keyboard_combo.append("__auto__", "Auto-detect USB Keyboard")
            for dev in keyboards:
                self.keyboard_combo.append(dev.path, f"{dev.name} ({dev.path})")
            if prev_kb and any(d.path == prev_kb for d in keyboards):
                self.keyboard_combo.set_active_id(prev_kb)
            else:
                self.keyboard_combo.set_active_id("__auto__")

            self._mouse_entries = mice
            prev_mouse = self.mouse_combo.get_active_id() or self._config.get("mouse_path")
            self.mouse_combo.remove_all()
            self.mouse_combo.append("__auto__", "Auto-detect USB Mouse")
            for dev in mice:
                self.mouse_combo.append(dev.path, f"{dev.name} ({dev.path})")
            if prev_mouse and any(d.path == prev_mouse for d in mice):
                self.mouse_combo.set_active_id(prev_mouse)
            else:
                self.mouse_combo.set_active_id("__auto__")
        finally:
            self._updating_ui = False

        if bluez["configured"] and bluez["service_active"]:
            self.bluez_status_label.set_text("Gaming HID Ready")
            if not self._bt_running:
                self._set_header_pill("Bluetooth Ready", "pill-ready")
        elif bluez["configured"]:
            self.bluez_status_label.set_text("Configured (service inactive)")
            if not self._bt_running:
                self._set_header_pill("BlueZ Inactive", "pill-warn")
        else:
            self.bluez_status_label.set_text("Stock BlueZ (needs Gaming Mode)")
            if not self._bt_running:
                self._set_header_pill("Needs BlueZ Setup", "pill-warn")

        if bonded:
            names = ", ".join(p.get("name") or p.get("address") or "Unknown" for p in bonded)
            self.bonded_label.set_text(f"Bonded phones: {names}")
        else:
            self.bonded_label.set_text("Bonded phones: none yet (pairs on Start)")

        self._apply_usb_info(usb_info)
        self._sync_action_sensitivity()
        return False

    def _on_preset_changed(self, _widget):
        if self._updating_ui:
            return
        self._save_widget_config()
        self._update_preset_details()

    def _on_setting_changed(self, _widget):
        self._save_widget_config()

    def _on_refresh_clicked(self, _btn):
        self._refresh_all_async()

    def _on_clear_logs_clicked(self, _btn):
        self.log_buffer.set_text("")

    def _ensure_worker_and_send(self, payload, title, is_session=False):
        if is_session:
            if self._bt_running or self._busy_task:
                return
        elif self._busy_task or self._bt_running:
            return

        if is_session:
            self._bt_running = True
            self._input_state = "WAITING"
        else:
            self._busy_task = True
        self._append_log(f"\n=== {title} ===\n")
        self._sync_action_sensitivity()

        proc = self._worker_proc
        if proc is not None and proc.poll() is None and self._worker_ready:
            self._write_worker_json(payload)
            return

        self._pending_worker_action = payload
        if proc is not None and proc.poll() is None:
            return

        self._worker_ready = False
        worker_cmd = _wrap_privileged(_cli_executable() + ["_worker"])
        try:
            self._worker_proc = subprocess.Popen(
                worker_cmd,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception as exc:
            self._append_log(f"[Failed to start helper: {exc}]\n")
            self._pending_worker_action = None
            self._bt_running = False
            self._busy_task = False
            self._input_state = "IDLE"
            self._sync_action_sensitivity()
            return

        threading.Thread(
            target=self._stream_worker_output,
            args=(self._worker_proc,),
            daemon=True,
        ).start()

    def _write_worker_json(self, payload):
        proc = self._worker_proc
        if proc is None or proc.poll() is not None or proc.stdin is None:
            return False
        try:
            proc.stdin.write(json.dumps(payload) + "\n")
            proc.stdin.flush()
            return True
        except OSError as exc:
            self._append_log(f"[Worker write failed: {exc}]\n")
            return False

    def _stream_worker_output(self, proc):
        try:
            for line in proc.stdout:
                stripped = line.strip()
                if stripped == "WORKER_EVENT:READY":
                    GLib.idle_add(self._on_worker_ready, proc)
                elif stripped.startswith("INPUT_STATE:"):
                    state_name = stripped.split(":", 1)[1].strip()
                    GLib.idle_add(self._handle_input_state_marker, state_name)
                elif stripped.startswith("WORKER_EVENT:SESSION_DONE:"):
                    rc = int(stripped.split(":", 2)[2])
                    GLib.idle_add(self._on_bt_session_done, rc)
                elif stripped.startswith("WORKER_EVENT:TASK_DONE:"):
                    rc = int(stripped.split(":", 2)[2])
                    GLib.idle_add(self._on_worker_task_done, rc)
                else:
                    GLib.idle_add(self._append_log, line)
        except Exception:
            pass
        rc = proc.wait()
        GLib.idle_add(self._on_worker_exited, proc, rc)

    def _on_worker_ready(self, proc):
        if self._worker_proc is not proc:
            return False
        self._worker_ready = True
        pending = self._pending_worker_action
        self._pending_worker_action = None
        if pending is not None:
            self._write_worker_json(pending)
        return False

    def _handle_input_state_marker(self, new_state):
        self._input_state = new_state
        if self._bt_running:
            self._sync_action_sensitivity()
        return False

    def _on_bt_session_done(self, rc):
        self._bt_running = False
        self._input_state = "IDLE"
        if self._screen_proc is not None:
            self._stop_screen_mirror()
        if rc == 0:
            self._append_log("\n[Bluetooth session stopped cleanly]\n")
            self._set_header_pill("Bluetooth Ready", "pill-ready")
        else:
            self._append_log(f"\n[Bluetooth session exited with code {rc}]\n")
            self._set_header_pill(f"Exited ({rc})", "pill-error")
        self._sync_action_sensitivity()
        self._refresh_all_async()
        return False

    def _on_worker_task_done(self, rc):
        self._busy_task = False
        self._append_log(f"[Done: exit code {rc}]\n")
        self._sync_action_sensitivity()
        self._refresh_all_async()
        return False

    def _on_worker_exited(self, proc, rc):
        if self._worker_proc is not proc:
            return False
        self._worker_proc = None
        self._worker_ready = False
        self._pending_worker_action = None
        was_running = self._bt_running
        was_busy = self._busy_task
        self._bt_running = False
        self._busy_task = False
        self._input_state = "IDLE"
        if self._screen_proc is not None:
            self._stop_screen_mirror()
        if rc in (126, 127):
            self._append_log("[Authentication cancelled]\n")
            self._set_header_pill("Auth Cancelled", "pill-warn")
        elif was_running or was_busy:
            self._append_log(f"[Helper exited with code {rc}]\n")
            self._set_header_pill("Bluetooth Ready" if rc == 0 else f"Exited ({rc})", "pill-ready" if rc == 0 else "pill-error")
        self._sync_action_sensitivity()
        self._refresh_all_async()
        return False

    def _run_unprivileged_task(self, command, title):
        if self._busy_task or self._bt_running:
            return
        self._busy_task = True
        self._sync_action_sensitivity()
        self._append_log(f"\n=== {title} ===\n")

        def worker():
            rc = 1
            try:
                proc = subprocess.Popen(
                    command,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    bufsize=1,
                )
                for line in proc.stdout:
                    GLib.idle_add(self._append_log, line)
                rc = proc.wait()
            except Exception as exc:
                GLib.idle_add(self._append_log, f"[Error: {exc}]\n")
            finally:
                GLib.idle_add(self._on_worker_task_done, rc)

        threading.Thread(target=worker, daemon=True).start()

    def _on_doctor_clicked(self, _btn):
        self._run_unprivileged_task(_cli_executable() + ["doctor"], "System Doctor")

    def _on_bluez_setup_clicked(self, _btn):
        self._ensure_worker_and_send(
            {"cmd": "bluez_setup"},
            "Enable BlueZ Gaming HID Mode",
        )

    def _on_bluez_restore_clicked(self, _btn):
        self._ensure_worker_and_send(
            {"cmd": "bluez_restore"},
            "Restore Stock BlueZ",
        )

    def _on_bluez_forget_clicked(self, _btn):
        self._ensure_worker_and_send(
            {"cmd": "bluez_forget"},
            "Reset Bonded Phone Pairings",
        )

    def _on_capture_toggle_clicked(self, _btn):
        if not self._bt_running:
            return
        cmd = "release" if self._input_state == "ACTIVE" else "capture"
        self._write_worker_json({"cmd": cmd})

    def _on_start_stop_clicked(self, _btn):
        if self._bt_running:
            self._stop_bt_session()
            return
        self._start_bt_session()

    def _start_bt_session(self):
        self._save_widget_config()
        kb_id = self.keyboard_combo.get_active_id()
        kb_arg = "" if not kb_id or kb_id == "__auto__" else kb_id
        mouse_id = self.mouse_combo.get_active_id()
        mouse_arg = "" if not mouse_id or mouse_id == "__auto__" else mouse_id
        preset = self._selected_preset()
        payload = {
            "cmd": "start",
            "preset": preset,
            "device": kb_arg,
            "mouse": mouse_arg,
            "grab": self.grab_check.get_active(),
            "standby": self.standby_check.get_active(),
        }
        self._ensure_worker_and_send(payload, f"Starting Bluetooth ({preset})", is_session=True)

    def _stop_bt_session(self):
        self._append_log("\n[Stopping Bluetooth session...]\n")
        self.start_btn.set_sensitive(False)
        self.capture_btn.set_sensitive(False)
        self._stop_screen_mirror()
        if not self._write_worker_json({"cmd": "stop_session"}):
            self._bt_running = False
            self._input_state = "IDLE"
            self._sync_action_sensitivity()

    def _on_screen_toggle_clicked(self, _btn):
        if self._screen_proc is not None:
            self._stop_screen_mirror()
            return
        self._start_screen_mirror()

    def _start_screen_mirror(self):
        if self._screen_proc is not None or not self._bt_connected():
            return
        self._save_widget_config()
        cmd = _build_display_command(
            display_screen_off=self.screen_off_check.get_active(),
            display_audio=self.audio_check.get_active(),
            display_fullscreen=self.fullscreen_check.get_active(),
            display_max_fps=int(self.fps_combo.get_active_id() or 60),
            display_bit_rate=self.bitrate_combo.get_active_id() or "8M",
            display_max_size=int(self.size_combo.get_active_id() or 0),
            display_video_codec=self.codec_combo.get_active_id() or "h264",
            display_serial=self._config.get("display_serial"),
        )
        self._append_log("\n=== Starting USB Screen & Audio ===\n")
        try:
            self._screen_proc = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
            )
        except Exception as exc:
            self._append_log(f"[Failed to start USB Screen: {exc}]\n")
            self._screen_proc = None
            return
        self._sync_action_sensitivity()
        threading.Thread(
            target=self._stream_screen_output,
            args=(self._screen_proc,),
            daemon=True,
        ).start()

    def _stream_screen_output(self, proc):
        rc = 0
        try:
            for line in proc.stdout:
                GLib.idle_add(self._append_log, line)
            rc = proc.wait()
        except Exception:
            rc = 1
        GLib.idle_add(self._on_screen_exited, proc, rc)

    def _on_screen_exited(self, proc, rc):
        if self._screen_proc is not proc:
            return False
        self._screen_proc = None
        if rc == 0:
            self._append_log("[USB Screen closed]\n")
        else:
            self._append_log(f"[USB Screen exited with code {rc}]\n")
        self._sync_action_sensitivity()
        return False

    def _stop_screen_mirror(self):
        proc = self._screen_proc
        if proc is None:
            return
        try:
            proc.terminate()
        except Exception:
            pass

    def _on_delete_event(self, _window, _event):
        if self._screen_proc is not None:
            self._stop_screen_mirror()
        worker = self._worker_proc
        if worker is not None and worker.poll() is None:
            self._write_worker_json({"cmd": "quit"})
            try:
                worker.wait(timeout=3.0)
            except subprocess.TimeoutExpired:
                pass
        return False


class BTPlayApplication(Gtk.Application):
    def __init__(self):
        super().__init__(application_id="dev.btplay.app")
        self.window = None

    def do_activate(self):
        _apply_css()
        if self.window is None:
            self.window = BTPlayWindow(self)
        self.window.show_all()
        self.window.present()


def launch_gui():
    app = BTPlayApplication()
    return app.run(None)
