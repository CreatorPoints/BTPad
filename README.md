<div align="center">

<img src="assets/btplay.svg" alt="BTPlay Logo" width="84" height="84" />

# BTPlay

**Play native mobile games on your Linux screen with real keyboard, mouse, or gamepad controls — zero Android emulator bloat.**

[![Linux](https://img.shields.io/badge/Platform-Linux-2f6feb?style=flat-square)](#installation)
[![Python](https://img.shields.io/badge/Python-3.10%2B-3776ab?style=flat-square)](#installation)
[![Bluetooth HID](https://img.shields.io/badge/Bluetooth-HID%200x1124-0082fc?style=flat-square)](#how-it-works)
[![USB Mirror](https://img.shields.io/badge/Display%20%26%20Audio-scrcpy%20USB-2ea44f?style=flat-square)](#usb-display--audio-mirroring)

[Desktop App](#desktop-app) • [Quick Start](#quick-start) • [Presets & Controls](#built-in-presets) • [CLI Reference](#cli-reference)

</div>

---

**BTPlay** turns your Linux external USB keyboard (and mouse) into a Classic Bluetooth HID **Gamepad** or **Keyboard + Mouse** (`0x1124`) for Android, PC, or any Bluetooth HID host. Pair it with optional USB display & stereo audio mirroring (`scrcpy`) and your phone runs natively at full speed with its **physical screen turned off**.

Only your selected external keyboard and mouse are grabbed while connected—your built-in laptop keyboard and touchpad stay free to use normally.

## How It Works

```mermaid
flowchart LR
    KBD["External USB Keyboard & Mouse"] -->|"evdev grab"| BTPLAY["BTPlay (BlueZ HID + GTK 3 / CLI)"]
    BTPLAY -->|"Bluetooth Classic PSM 17 & 19"| PHONE["Android Phone (Physical Screen Off)"]
    PHONE -->|"USB ADB Video + Stereo Audio"| SCRCPY["scrcpy Display Window"]
    LAPTOP["Built-in Laptop Keyboard & Touchpad"] -.->|"Untouched"| USER["Normal Desktop Control"]
```

## Features

| Feature | What It Gives You |
| :--- | :--- |
| **Native Desktop App (`btplay gui`)** | Clean GTK 3 control panel with preset switcher, device pickers, USB display/audio toggles, BlueZ toggle, `pkexec` auth, and live terminal logs. |
| **Gamepad & Native KBM Modes** | Emulate a Classic Bluetooth HID Gamepad (`default`, `efootball`) or a native Keyboard + Mouse (`kbm`, `minecraft`). |
| **USB Display & Audio (`--display`)** | Stream low-latency video (`--video-buffer=0`) and stereo audio (`--audio-buffer=25` ms) over USB via `scrcpy` with `--turn-screen-off`. |
| **Gaming Input Pipeline** | Precompiled struct HID packing, `SYN_REPORT` key coalescing, 166 Hz anti-bufferbloat mouse pacing, L2CAP `SO_PRIORITY` + tight `SO_SNDBUF`, and elevated input scheduling. |
| **Smart Device Isolation** | Auto-detects external USB keyboards/mice and excludes built-in laptop keyboards and touchpads (`ELAN`, `Synaptics`, I2C). |
| **Zero-Bloat Stack** | Pure Python stdlib + native Linux system packages (`python3-dbus`, `python3-gi`, `python3-evdev`, `bluez`). |
| **Private Config & Profiles** | Custom JSON profiles and settings stored per-user in `~/.config/btplay/` (`0700` dir, `0600` files). |

## Installation

### Recommended (One-Step Installer)

Installs system dependencies (`apt-get`, `dnf`, `pacman`, or `zypper`), installs SHA-256 verified `scrcpy` `v5.0.1` (`x86_64`) for USB display + audio, and adds the `btplay` command + **BTPlay** desktop app launcher:

```bash
git clone https://github.com/CreatorPoints/BTPlay.git
cd BTPlay
./install.sh
```

| Flag | Purpose |
| :--- | :--- |
| `./install.sh --dev` | Link `/usr/local/bin/btplay` directly to this repository |
| `./install.sh --no-scrcpy` | Skip installing/upgrading `scrcpy` |
| `./install.sh --uninstall` | Remove `/usr/local/bin/btplay`, desktop entry, icon, and installed libraries |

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

Open **BTPlay** from your Ubuntu/Linux Applications menu, or launch from terminal:

```bash
btplay gui
```

1. Choose a preset (`Default Gamepad`, `Default Keyboard & Mouse`, `eFootball Gamepad`, or `Minecraft Keyboard & Mouse`).
2. Pick your external keyboard, mouse (for `kbm` presets), and **USB Display & Audio** tweaks.
3. Click **Start** and authorize via the graphical PolicyKit prompt.
4. On your phone, open **Bluetooth Settings** and connect to **`Default BTPlay`**, **`KBM BTPlay`**, **`eFootball BTPlay`**, or **`Minecraft BTPlay`**.

> [!NOTE]
> If you previously paired your PC under a different profile (such as switching between Gamepad and Keyboard+Mouse, or from a normal laptop pairing), unpair/forget it on the phone first so Android refreshes the HID descriptor.

### CLI Workflow

```bash
sudo btplay init
sudo btplay start
```

Or launch any preset directly with USB display + audio mirroring:

```bash
sudo btplay start --preset minecraft --display
sudo btplay start --preset efootball --display --fullscreen
```

### Android Companion App (Zero Developer Options)

Prefer not to turn on Android Developer Options? Download **`btplay-companion.apk`** from the [GitHub Releases](https://github.com/CreatorPoints/BTPlay/releases) page (the app automatically checks GitHub Releases on launch and prompts to update itself when a newer version is available):

1. Open **BTPlay Companion** on your Android phone and tap **Start Companion Stream** — it displays a random **6-digit code** and broadcasts on local Wi-Fi via mDNS.
2. On your PC in `btplay gui`, set Screen & Audio Mirror to **BTPlay Companion App (6-Digit Code)**, click **Find Phone** (or leave IP blank for auto mDNS), enter the **6-digit code**, and click **Start**.
3. Pair Bluetooth once using **Pair / Connect Bluetooth Input** in the Android app to connect to `Default BTPlay`, `KBM BTPlay`, `eFootball BTPlay`, or `Minecraft BTPlay`.

> [!NOTE]
> The Companion App performs an ephemeral **ECDH P-256** key exchange with mutual **HMAC-SHA256** authentication bound to the 6-digit code and encrypts video/audio frames with **AES-256-GCM**. For turning the physical phone screen completely off (`--turn-screen-off`), use **USB / Wireless ADB (scrcpy)** mode.
> If maintaining your own fork, set GitHub Actions secrets (`ANDROID_KEYSTORE_BASE64`, `ANDROID_KEYSTORE_PASS`, `ANDROID_KEY_PASS`, `ANDROID_KEY_ALIAS`) so release APKs use one persistent signing certificate for seamless in-place Android updates.

### USB & Wi-Fi Display + Audio Mirroring (`scrcpy`)

No free USB port for your phone? **BTPlay** automatically falls back from **USB** to **Wi-Fi Wireless Debugging** and tunes `scrcpy` for your Wi-Fi band:

- **2.4 GHz Wi-Fi (`wifi_24ghz`)**: `1024` max size, `3M` H.265, `30 ms` video buffer, `60 ms` audio buffer (`64K`) — keeps airtime low so 2.4 GHz Bluetooth HID input stays responsive without radio stutter.
- **5 GHz Wi-Fi (`wifi_5ghz`)**: `1600` max size, `8M` H.264, `15 ms` video buffer, `40 ms` audio buffer (`96K`) — sharp 60 FPS wireless play.
- **USB (`usb`)**: Native resolution, `16M` H.264, `0 ms` video buffer, `25 ms` audio buffer (`128K`).

#### Cable-Free Wi-Fi Setup (Android 11+)

1. On Android, open **Settings -> Developer options -> Wireless debugging** and tap **Pair device with pairing code**.
2. In `btplay gui`, click **Pair Wi-Fi...** (or run `btplay wifi pair <ip:pair_port>`) and enter the pairing address + 6-digit code.
3. Enable **Mirror phone screen & audio (Auto USB -> Wi-Fi)** and click **Start** — BTPlay auto-discovers your paired phone via mDNS (or saved Wi-Fi IP) with zero USB ports used by the phone.

*(Using USB instead? Enable **USB Debugging**, connect a USB data cable, and accept **Allow USB debugging** — or run `btplay wifi tcpip` once while plugged in to switch to Wi-Fi port `5555` and unplug.)*

> [!TIP]
> You can check system readiness—Python modules, BlueZ `--noplugin=input`, Bluetooth adapter, detected keyboards/mice, and `scrcpy` audio support—anytime with `btplay doctor`.

## Built-in Presets

| Preset | Bluetooth Name | Mode | Best For |
| :--- | :--- | :--- | :--- |
| `default` | `Default BTPlay` | `gamepad` | Universal Bluetooth gamepad games |
| `kbm` | `KBM BTPlay` | `kbm` | Universal native Keyboard + Mouse on mobile |
| `efootball` | `eFootball BTPlay` | `gamepad` | eFootball Mobile (`Space` Sprint `R2`, `O` Pause `Start`) |
| `minecraft` | `Minecraft BTPlay` | `kbm` | Minecraft Mobile (native KBM passthrough) |

### Gamepad Controls (`default` / `efootball`)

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

- **Keyboard**: Forwards keys and modifiers (`WASD`, `Space`, `Shift`, `Ctrl`, `1-9`, `Esc`, `E`, `Q`, `F1-F12`, etc.) using 6-key rollover USB HID reports.
- **Mouse**: Forwards relative X/Y motion, scroll wheel, and `Left`/`Right`/`Middle`/`Side`/`Extra` mouse buttons from your external USB mouse.

## CLI Reference

| Command | Description |
| :--- | :--- |
| `btplay gui` | Launch the native GTK 3 desktop app |
| `sudo btplay init` | Interactive setup wizard (preset, keyboard, mouse, BlueZ check) |
| `sudo btplay start [options]` | Start the Bluetooth HID server (and optional `--display` USB mirror) |
| `btplay display [options]` | Standalone USB/Wi-Fi screen & audio mirror with phone screen off |
| `btplay companion [options]` | Receive encrypted screen & game audio from BTPlay Companion app |
| `btplay wifi status\|pair\|connect\|tcpip` | Pair or connect Android Wireless Debugging for cable-free display |
| `btplay devices [--all]` | List detected keyboards and mice (`*` marks saved devices) |
| `btplay presets list` | List built-in presets and custom profiles |
| `btplay presets show [name]` | Show keybindings or passthrough summary |
| `btplay presets use <name>` | Set default preset/profile (updates `<Preset> BTPlay` name) |
| `btplay presets export <name> <file>` | Export a preset/profile to JSON for customization |
| `btplay presets import <name> <file>` | Import a custom JSON keymap into `~/.config/btplay/profiles/` |
| `btplay bluez status` | Show BlueZ service and `--noplugin=input` status |
| `sudo btplay bluez setup` | Enable `--noplugin=input` systemd drop-in |
| `sudo btplay bluez restore` | Remove drop-in and restore default laptop Bluetooth |
| `sudo btplay bluez forget [mac]` | Remove stale paired phone bonds from BlueZ if pairing fails |
| `btplay doctor` | Run diagnostics and HID self-tests |

<details>
<summary><strong>All <code>btplay start</code> flags</strong></summary>

- `-d, --device <path>` — Specific keyboard `/dev/input/event*` path
- `-m, --mouse <path>` — Specific mouse `/dev/input/event*` path (for `kbm` presets)
- `--pick` — Interactively choose input devices before starting
- `-p, --preset <name>` — Override active preset or custom profile
- `-k, --keymap <file>` — Load a custom JSON keymap file directly
- `-n, --name <name>` — Override advertised Bluetooth device name
- `--no-grab` — Do not exclusively grab input devices
- `--auto-setup` — Configure BlueZ `--noplugin=input` without prompting
- `--fresh` — Remove stale paired phone bonds before advertising
- `--no-install-deps` — Skip automatic system dependency checks
- `--display` — Mirror Android screen and audio over USB via `scrcpy`
- `--keep-screen-on` — Keep the phone screen on when `--display` is active
- `--fullscreen` — Launch USB display mirror in fullscreen
- `--no-audio` — Disable audio forwarding in USB display mirror
- `--max-fps <N>` — Limit USB display frame rate
- `--bit-rate <rate>` — Set video bit rate (e.g. `16M`)
- `--max-size <N>` — Cap max display resolution dimension (e.g. `1024`, `1280`, `1920`)
- `--video-codec <codec>` — Select video codec (`h264`, `h265`)
- `--wifi <ip[:port]>` — Android Wi-Fi ADB target for wireless fallback
- `--companion` — Receive screen & audio from BTPlay Companion Android app
- `--code <6digits>` — 6-digit pairing code shown on BTPlay Companion
- `--target <ip:port>` — BTPlay Companion IP:Port (auto-discovered via mDNS if omitted)
- `--tuning <profile>` — Display profile (`auto`, `usb`, `wifi_5ghz`, `wifi_24ghz`)
- `--serial <id>` — Target a specific ADB device serial

</details>

## Restoring Default Laptop Bluetooth

When you finish playing and want BlueZ's default `input` plugin re-enabled (for connecting Bluetooth mice, keyboards, or headphones to your laptop), click **Restore Normal BT** in the desktop app or run:

```bash
sudo btplay bluez restore
```

## Project Layout

```text
btplay/
├── gui.py             # GTK 3 desktop app (preset switcher, device/display tweaks, live logs)
├── cli.py             # CLI parser and subcommand dispatch
├── bt_hid.py          # BlueZ D-Bus Profile/Agent and L2CAP PSM 17/19 HID server
├── hid_descriptor.py  # Gamepad & Combo Keyboard+Mouse HID descriptors and SDP builder
├── input_reader.py    # Evdev keyboard/mouse capture and HID report translation
├── devices.py         # Evdev + sysfs keyboard/mouse discovery (excludes built-in touchpads)
├── display.py         # USB scrcpy screen/audio mirror with desktop-user privilege drop
├── presets.py         # Built-in presets (default, kbm, efootball, minecraft)
├── config.py          # Private per-user config & profile storage (~/.config/btplay)
├── bluez_setup.py     # Systemd drop-in management for BlueZ --noplugin=input
├── onboarding.py      # Interactive btplay init setup wizard
├── doctor.py          # System readiness diagnostics and HID packet self-tests
└── deps.py            # Native system package check & installer
```

## Development

Run the test suite:

```bash
python3 -m unittest discover -s tests -v
```
