PRESETS = {
    "default": {
        "mode": "gamepad",
        "label": "Default Gamepad",
        "description": "Universal Bluetooth gamepad layout (WASD + Arrows + J/K/L/I)",
        "default_name": "Default BTPlay",
        "bindings": {
            "KEY_W": "LS_UP",
            "KEY_S": "LS_DOWN",
            "KEY_A": "LS_LEFT",
            "KEY_D": "LS_RIGHT",
            "KEY_UP": "RS_UP",
            "KEY_DOWN": "RS_DOWN",
            "KEY_LEFT": "RS_LEFT",
            "KEY_RIGHT": "RS_RIGHT",
            "KEY_J": "A",
            "KEY_K": "B",
            "KEY_L": "X",
            "KEY_I": "Y",
            "KEY_E": "L1",
            "KEY_Q": "L2",
            "KEY_U": "R1",
            "KEY_O": "R2",
            "KEY_ENTER": "START",
            "KEY_BACKSPACE": "SELECT",
            "KEY_TAB": "THUMBL",
            "KEY_H": "THUMBR",
            "KEY_1": "DPAD_UP",
            "KEY_2": "DPAD_DOWN",
            "KEY_3": "DPAD_LEFT",
            "KEY_4": "DPAD_RIGHT",
        },
    },
    "kbm": {
        "mode": "kbm",
        "label": "Default Keyboard & Mouse",
        "description": "Universal native Bluetooth Keyboard & Mouse passthrough",
        "default_name": "KBM BTPlay",
        "bindings": {},
    },
    "efootball": {
        "mode": "gamepad",
        "label": "eFootball Gamepad",
        "description": "eFootball Mobile layout (Space=Sprint R2, O=Pause)",
        "default_name": "eFootball BTPlay",
        "bindings": {
            "KEY_W": "LS_UP",
            "KEY_S": "LS_DOWN",
            "KEY_A": "LS_LEFT",
            "KEY_D": "LS_RIGHT",
            "KEY_UP": "RS_UP",
            "KEY_DOWN": "RS_DOWN",
            "KEY_LEFT": "RS_LEFT",
            "KEY_RIGHT": "RS_RIGHT",
            "KEY_J": "A",
            "KEY_K": "B",
            "KEY_L": "X",
            "KEY_I": "Y",
            "KEY_E": "L1",
            "KEY_Q": "L2",
            "KEY_SPACE": "R2",
            "KEY_U": "R1",
            "KEY_O": "START",
            "KEY_BACKSPACE": "SELECT",
            "KEY_TAB": "THUMBL",
            "KEY_H": "THUMBR",
            "KEY_1": "DPAD_UP",
            "KEY_2": "DPAD_DOWN",
            "KEY_3": "DPAD_LEFT",
            "KEY_4": "DPAD_RIGHT",
        },
    },
    "minecraft": {
        "mode": "kbm",
        "label": "Minecraft Keyboard & Mouse",
        "description": "Native Bluetooth Keyboard & Mouse passthrough for Minecraft Mobile",
        "default_name": "Minecraft BTPlay",
        "bindings": {},
    },
}


def default_bt_name(preset_name):
    if preset_name in PRESETS:
        return PRESETS[preset_name]["default_name"]
    label = str(preset_name).replace("-", " ").replace("_", " ").strip().title()
    return f"{label or 'Custom'} BTPlay"


def list_presets():
    return [
        {
            "name": name,
            "mode": spec["mode"],
            "label": spec["label"],
            "description": spec["description"],
            "default_name": spec["default_name"],
            "bindings": dict(spec["bindings"]),
        }
        for name, spec in PRESETS.items()
    ]


def get_preset(name):
    if name not in PRESETS:
        available = ", ".join(sorted(PRESETS.keys()))
        raise KeyError(f"Unknown preset '{name}'. Available presets: {available}")
    spec = PRESETS[name]
    return {
        "name": name,
        "mode": spec["mode"],
        "label": spec["label"],
        "description": spec["description"],
        "default_name": spec["default_name"],
        "bindings": dict(spec["bindings"]),
    }
