# BTPad — Keyboard to Bluetooth Console for eFootball Mobile

Turns your external Lenovo USB keyboard on Ubuntu into a Classic Bluetooth HID Gamepad (`0x1124`) that connects to your **Samsung Galaxy F62** (Android) to play **eFootball Mobile**.

Only the external USB keyboard is grabbed while connected; your built-in laptop keyboard remains free to use normally (e.g., `Ctrl+C` to stop).

## Quick Start

1. Clone and run in terminal (automatically installs `python3-dbus`, `python3-gi`, `python3-evdev`, and `bluez` if missing on `apt`, `dnf`, `pacman`, or `zypper`):
   ```bash
   sudo python3 Main.py
   ```
   On first run, it prompts to configure BlueZ (`--noplugin=input` via `/etc/systemd/system/bluetooth.service.d/btgamepad.conf`) so Linux lets Python handle the Bluetooth Gamepad HID channels (PSM 17 & 19). Press `Enter` (`Y`) to apply it automatically.

2. On your **Samsung Galaxy F62**:
   - Open **Settings -> Connections -> Bluetooth**.
   - Scan and tap **`eFootball BT Gamepad`** to pair & connect.
   - *(If you had previously paired your laptop to the phone as a regular PC, unpair it on the phone first so Android refreshes the gamepad profile.)*

3. Open **eFootball Mobile** and enter a **Match** (VS AI or Friend Match — eFootball Mobile enables controller input inside matches; menus remain touch-controlled).

## Default eFootball Controls

| Action | Keyboard Key | Gamepad Equivalent |
| :--- | :--- | :--- |
| Move Player | `W` `A` `S` `D` | Left Stick |
| Skill Moves / Cursor Flick / Knock-On | `Arrow Keys` | Right Stick |
| Low Pass / Pressure | `J` | `A` / Cross |
| Lofted Pass / Cross / Slide Tackle | `K` | `B` / Circle |
| Shoot / Clear / Teammate Pressure | `L` | `X` / Square |
| Through Ball | `I` | `Y` / Triangle |
| Sprint / Dash | `Space` | `R2` / `RT` |
| Cursor Switch / 1-2 Run | `E` | `L1` / `LB` |
| Match-up / Shield Ball | `Q` | `L2` / `LT` |
| Close Control / Modifier | `U` | `R1` / `RB` |
| Attack / Defense Mentality | `1` `2` `3` `4` | D-Pad |
| Pause / Select | `O` / `Backspace` | `Start` / `Select` |
| L3 / R3 | `Tab` / `H` | `L3` / `R3` |

Edit [keymap.json](keymap.json) anytime to customize keys.

## Restoring Normal Laptop Bluetooth

When you are done playing and want BlueZ's default `input` plugin re-enabled (e.g., to connect Bluetooth mice/keyboards to your laptop):
```bash
sudo python3 Main.py --restore-bluez
```
