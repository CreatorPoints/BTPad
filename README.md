# BTPlay

Turn your Linux external USB keyboard (and mouse) into a Classic Bluetooth HID Gamepad or Keyboard+Mouse (`0x1124`) for Android, PC, or any Bluetooth HID host — with a native Linux desktop app, CLI, and optional low-latency **USB display & audio mirroring** (keeping the phone's screen off).

Only the selected external keyboard and mouse are grabbed while connected; your built-in laptop keyboard and touchpad remain free to use normally (e.g., `Ctrl+C` or clicking **Stop**).

## Features

- **Native Desktop App (`btplay gui`)**: Clean GTK 3 control panel with preset switcher, device selectors, USB display/audio toggles, BlueZ status toggle, graphical `pkexec` authentication, and an embedded terminal log view.
- **Gamepad & Native KBM Modes**: Emulate a Classic Bluetooth HID Gamepad (`default`, `efootball`) or a native Bluetooth HID Keyboard + Mouse (`kbm`, `minecraft`).
- **USB Display + Audio Mirroring (`--display` / `btplay display`)**: Mirror your Android screen and stereo audio to your laptop over USB via `scrcpy` with the phone's physical screen turned off (`--turn-screen-off`).
- **Smart Device Isolation**: Auto-detects external USB keyboards and mice while keeping built-in laptop keyboards and touchpads ungrabbed.
- **Preset & Profile Management**: Built-in presets plus exportable/importable custom JSON profiles stored privately in `~/.config/btplay/` (`0700`/`0600`).
- **Automatic BlueZ Management**: Configures BlueZ `--noplugin=input` cleanly via systemd drop-in and restores default laptop Bluetooth with one click or command.
- **Zero Bloat**: Pure Python standard library plus native Linux system packages (`python3-dbus`, `python3-gi`, `python3-evdev`, `bluez`).

## Installation

### Recommended (Installer Script)

Installs required system dependencies (`apt-get`, `dnf`, `pacman`, or `zypper`), installs SHA-256 verified `scrcpy` `v5.0.1` (`x86_64`), and installs `btplay` + the **BTPlay** desktop launcher:

```bash
git clone https://github.com/CreatorPoints/BTPlay.git
cd BTPlay
./install.sh
```

Installer options:
- `./install.sh --dev` — link `/usr/local/bin/btplay` directly to this repository
- `./install.sh --no-scrcpy` — skip installing `scrcpy`
- `./install.sh --uninstall` — remove `/usr/local/bin/btplay`, desktop entry, icon, and installed libraries

### Alternative (`pipx` or Direct Module)

```bash
pipx install --system-site-packages .
```

Or run directly from the repository without installing:

```bash
python3 -m btplay gui
python3 -m btplay --help
```

## Quick Start

### Desktop App

Open **BTPlay** from your Applications menu, or run:

```bash
btplay gui
```

1. Pick a preset (`Default Gamepad`, `Default Keyboard & Mouse`, `eFootball Gamepad`, or `Minecraft Keyboard & Mouse`).
2. Tweak your keyboard, mouse, exclusive grab, and USB Display & Audio (`scrcpy`) options.
3. Click **Start** (enter your password in the PolicyKit prompt).
4. Pair/connect from your phone's Bluetooth settings to **`Default BTPlay`**, **`KBM BTPlay`**, **`eFootball BTPlay`**, or **`Minecraft BTPlay`** (`<Preset> BTPlay`).

*(Note: If you previously paired your PC under a different profile—such as switching between Gamepad and Keyboard+Mouse—unpair/forget it on the phone first so the HID descriptor refreshes.)*

### CLI

1. Run the interactive first-time setup wizard:
   ```bash
   sudo btplay init
   ```

2. Start the Bluetooth HID server:
   ```bash
   sudo btplay start
   ```
   Or start with **USB display + audio mirroring** (phone screen off, audio + video on your laptop — requires Android USB Debugging enabled):
   ```bash
   sudo btplay start --display
   sudo btplay start --preset minecraft --display
   ```

## Built-in Presets

| Preset | Bluetooth Name | Mode | Description |
| :--- | :--- | :--- | :--- |
| `default` | `Default BTPlay` | `gamepad` | Default Gamepad layout |
| `kbm` | `KBM BTPlay` | `kbm` | Default Keyboard & Mouse passthrough |
| `efootball` | `eFootball BTPlay` | `gamepad` | eFootball Mobile layout (`Space` Sprint `R2`, `O` Pause `Start`) |
| `minecraft` | `Minecraft BTPlay` | `kbm` | Native Bluetooth Keyboard + Mouse passthrough for Minecraft Mobile |

### Gamepad Key Bindings (`default` / `efootball`)

| Action | `default` Key | `efootball` Key | Gamepad Equivalent |
| :--- | :--- | :--- | :--- |
| Move | `W` `A` `S` `D` | `W` `A` `S` `D` | Left Stick |
| Camera / Skill / RS | `Arrow Keys` | `Arrow Keys` | Right Stick |
| Face Buttons | `J` `K` `L` `I` | `J` `K` `L` `I` | `A` `B` `X` `Y` |
| Bumpers | `E` / `U` | `E` / `U` | `L1` / `R1` |
| Triggers | `Q` / `O` | `Q` / `Space` | `L2` / `R2` |
| D-Pad | `1` `2` `3` `4` | `1` `2` `3` `4` | D-Pad (Up/Down/Left/Right) |
| Start / Select | `Enter` / `Backspace` | `O` / `Backspace` | `Start` / `Select` |
| Stick Clicks | `Tab` / `H` | `Tab` / `H` | `L3` / `R3` |

### Keyboard + Mouse Passthrough (`kbm` / `minecraft`)

- **Keyboard**: Forwards standard keys and modifiers (`WASD`, `Space`, `Shift`, `Ctrl`, `1-9`, `Esc`, `E`, `Q`, `F1-F12`, etc.) using 6-key rollover USB HID reports.
- **Mouse**: Forwards relative X/Y movement, scroll wheel, and `Left`/`Right`/`Middle`/`Side`/`Extra` mouse buttons from your external USB mouse.

## CLI Reference

| Command | Description |
| :--- | :--- |
| `btplay gui` | Launch the native GTK 3 BTPlay desktop app |
| `sudo btplay init` | Interactive setup wizard (preset, keyboard, mouse for `kbm`, BlueZ check) |
| `sudo btplay start [options]` | Start the Bluetooth HID server (optionally with `--display` over USB) |
| `btplay display [options]` | Mirror Android display and audio over USB with phone screen off |
| `btplay devices [--all]` | List detected keyboards and mice (`*` marks saved devices) |
| `btplay presets list` | List built-in presets and custom profiles |
| `btplay presets show [name]` | Show keybindings or passthrough summary for a preset/profile |
| `btplay presets use <name>` | Switch default preset/profile (updates `<Preset> BTPlay` name) |
| `btplay presets export <name> <file>` | Export a preset/profile to JSON for customization |
| `btplay presets import <name> <file>` | Import a custom JSON keymap into `~/.config/btplay/profiles/` |
| `btplay bluez status` | Show BlueZ service and `--noplugin=input` status |
| `sudo btplay bluez setup` | Enable `--noplugin=input` systemd drop-in |
| `sudo btplay bluez restore` | Remove drop-in and restore default laptop Bluetooth |
| `btplay doctor` | Check dependencies, BlueZ status, scrcpy readiness, and run HID self-tests |

### `btplay start` Options

- `-d, --device <path>` — Specific keyboard `/dev/input/event*` path
- `-m, --mouse <path>` — Specific mouse `/dev/input/event*` path (for `kbm` presets)
- `--pick` — Interactively choose input devices before starting
- `-p, --preset <name>` — Override active preset or custom profile
- `-k, --keymap <file>` — Load a custom JSON keymap file directly
- `-n, --name <name>` — Override advertised Bluetooth device name
- `--no-grab` — Do not exclusively grab input devices
- `--auto-setup` — Configure BlueZ `--noplugin=input` without prompting
- `--no-install-deps` — Skip automatic system dependency checks
- `--display` — Mirror Android screen and audio over USB via `scrcpy`
- `--keep-screen-on` — Keep the phone screen on when `--display` is active
- `--fullscreen` — Launch USB display mirror in fullscreen
- `--no-audio` — Disable audio forwarding in USB display mirror
- `--max-fps <N>` — Limit USB display frame rate
- `--bit-rate <rate>` — Set video bit rate (e.g. `16M`)
- `--serial <id>` — Target a specific ADB USB device serial

## Restoring Default Bluetooth

When you finish playing and want BlueZ's default `input` plugin re-enabled (for connecting Bluetooth mice or keyboards to your PC), click **Restore Normal BT** in the desktop app or run:

```bash
sudo btplay bluez restore
```

## Development

Run the test suite:

```bash
python3 -m unittest discover -s tests -v
```
