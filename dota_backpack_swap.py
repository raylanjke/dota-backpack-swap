"""
Dota 2 backpack swap macro.

Moves items between inventory and backpack and back to trigger the 6-second
backpack cooldown on active items, triggered by a single hotkey.

IMPORTANT:
- Using automation/macros in online games may violate the game's Terms of Service
  and can lead to penalties (including bans). Use at your own risk.
- You must configure slot coordinates for your resolution/UI scale.
- Run the script as Administrator if hotkeys do not work in-game.

Dependencies (for .py version):
    pip install keyboard pyautogui
"""

import ctypes
import ctypes.wintypes
import json
import os
import sys
import threading
import time

import pyautogui

# -----------------------------
# CONFIG
# -----------------------------

DEFAULT_CONFIG = {
    # Hotkey to trigger the swap. Examples: "f8", "ctrl+alt+b".
    "hotkey": "F8",
    # Hotkey to print current mouse position (for calibration).
    "calibration_hotkey": "F7",
    # Hotkey to exit the script.
    "exit_hotkey": "F10",
    # Delay between mouse actions (seconds). Increase if the game misses inputs.
    # 0.04+ is safer for Source 2 (~33.3ms per server tick at 30 tick).
    "action_delay": 0.04,
    # Duration of mouse movement during drag (seconds). A small non-zero value
    # helps the game register the drag instead of an instant teleport.
    "move_duration": 0.02,
    # Delay after moving items to backpack before moving them back (seconds).
    "back_delay": 0.05,
    # Screen coordinates (x, y) for each slot.
    # Inventory slots (top 6): inv1-inv3 top row, inv4-inv6 bottom row.
    # Backpack slots (bottom 3): bp1-bp3.
    "slots": {
        "inv1": [1175, 965],
        "inv2": [1243, 964],
        "inv3": [1309, 962],
        "inv4": [1169, 1006],
        "inv5": [1234, 1005],
        "inv6": [1297, 1009],
        "bp1": [1168, 1053],
        "bp2": [1239, 1055],
        "bp3": [1298, 1053],
    },
    # Which inventory slots to cycle through the 3 backpack slots.
    # Default covers all 6 inventory slots in two passes.
    "swap_passes": [
        [["inv1", "bp1"], ["inv2", "bp2"], ["inv3", "bp3"]],
        [["inv4", "bp1"], ["inv5", "bp2"], ["inv6", "bp3"]],
    ],
}

CONFIG_NAME = "dota_backpack_swap_config.json"


def get_base_dir() -> str:
    """Directory containing the script or the frozen exe."""
    if getattr(sys, "frozen", False):
        return os.path.dirname(sys.executable)
    return os.path.dirname(os.path.abspath(__file__))


def normalize_config(cfg: dict) -> dict:
    merged = dict(DEFAULT_CONFIG)
    merged.update(cfg or {})
    merged["slots"] = {k: tuple(v) for k, v in merged.get("slots", DEFAULT_CONFIG["slots"]).items()}
    merged["swap_passes"] = [
        [tuple(pair) for pair in p]
        for p in merged.get("swap_passes", DEFAULT_CONFIG["swap_passes"])
    ]
    return merged


def load_config() -> dict:
    """Load config from JSON next to the script/exe if it exists.

    Defaults are baked in (including the user's coordinates), so the exe works
    as a single file with no extra config. If a config file is present, its
    values override defaults.
    """
    config_path = os.path.join(get_base_dir(), CONFIG_NAME)
    user_cfg = {}
    if os.path.exists(config_path):
        try:
            with open(config_path, "r", encoding="utf-8") as f:
                user_cfg = json.load(f)
            print(f"Loaded config: {config_path}")
        except Exception as e:
            print(f"Warning: failed to read config ({e}), using built-in defaults.")
    cfg = normalize_config(user_cfg)
    cfg["config_path"] = config_path
    return cfg


def save_config(cfg: dict) -> None:
    """Save config next to the exe/script so binds persist."""
    config_path = cfg.get("config_path") or os.path.join(get_base_dir(), CONFIG_NAME)
    to_save = {
        "hotkey": cfg["hotkey"],
        "calibration_hotkey": cfg["calibration_hotkey"],
        "exit_hotkey": cfg["exit_hotkey"],
        "action_delay": float(cfg["action_delay"]),
        "move_duration": float(cfg.get("move_duration", 0.02)),
        "back_delay": float(cfg["back_delay"]),
        "slots": {k: list(v) for k, v in cfg["slots"].items()},
        "swap_passes": [[list(pair) for pair in p] for p in cfg["swap_passes"]],
    }
    with open(config_path, "w", encoding="utf-8") as f:
        json.dump(to_save, f, indent=2, ensure_ascii=False)
    cfg["config_path"] = config_path
    print(f"Saved: {config_path}")


CFG = {}
HOTKEY = CALIBRATION_HOTKEY = EXIT_HOTKEY = ""
ACTION_DELAY = MOVE_DURATION = BACK_DELAY = 0.0
SLOTS = {}
SWAP_PASSES = []


def apply_config(cfg: dict) -> None:
    global CFG, HOTKEY, CALIBRATION_HOTKEY, EXIT_HOTKEY, ACTION_DELAY, MOVE_DURATION, BACK_DELAY, SLOTS, SWAP_PASSES
    CFG = cfg
    HOTKEY = str(cfg["hotkey"]).upper()
    CALIBRATION_HOTKEY = str(cfg["calibration_hotkey"]).upper()
    EXIT_HOTKEY = str(cfg["exit_hotkey"]).upper()
    ACTION_DELAY = float(cfg["action_delay"])
    MOVE_DURATION = float(cfg.get("move_duration", 0.02))
    BACK_DELAY = float(cfg["back_delay"])
    SLOTS = cfg["slots"]
    SWAP_PASSES = cfg["swap_passes"]

# Failsafe: move mouse to the top-left corner of the screen to abort pyautogui.
pyautogui.FAILSAFE = True
pyautogui.PAUSE = 0.0

# -----------------------------
# IMPLEMENTATION
# -----------------------------

_lock = threading.Lock()

# Virtual-key codes for hotkeys (no admin required, no keyboard driver hooks).
VK = {
    "F1": 0x70, "F2": 0x71, "F3": 0x72, "F4": 0x73, "F5": 0x74, "F6": 0x75,
    "F7": 0x76, "F8": 0x77, "F9": 0x78, "F10": 0x79, "F11": 0x7A, "F12": 0x7B,
}
MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312


def parse_hotkey(name: str) -> tuple[int, int]:
    """Parse hotkey like 'F8' or 'ctrl+alt+f8' into (modifiers, vk)."""
    parts = [p.strip().upper() for p in str(name).split("+") if p.strip()]
    if not parts:
        raise ValueError("Empty hotkey")
    key = parts[-1]
    mods = 0
    for p in parts[:-1]:
        if p in ("CTRL", "CONTROL"):
            mods |= MOD_CONTROL
        elif p == "ALT":
            mods |= MOD_ALT
        elif p == "SHIFT":
            mods |= MOD_SHIFT
        else:
            raise ValueError(f"Unknown modifier: {p}")
    if key not in VK:
        raise ValueError(f"Unsupported key '{key}'. Supported: {', '.join(VK.keys())} (+ctrl/alt/shift)")
    return mods | MOD_NOREPEAT, VK[key]


def register_hotkey(hotkey_id: int, hotkey_name: str) -> None:
    mods, vk = parse_hotkey(hotkey_name)
    if not ctypes.windll.user32.RegisterHotKey(None, hotkey_id, mods, vk):
        err = ctypes.get_last_error()
        raise OSError(
            f"Failed to register hotkey '{hotkey_name}' (id={hotkey_id}, error={err}). "
            f"It may already be in use by another program."
        )


def move_item(src: str, dst: str) -> None:
    """Move an item from src slot to dst slot using a smooth mouse drag."""
    sx, sy = SLOTS[src]
    dx, dy = SLOTS[dst]
    pyautogui.moveTo(sx, sy)
    # Give the game client a moment to register hover/highlight on the slot.
    time.sleep(max(ACTION_DELAY, 0.01))
    pyautogui.mouseDown(button="left")
    time.sleep(ACTION_DELAY)
    # Smooth movement helps Source 2 register the drag (instant teleport can be missed).
    pyautogui.moveTo(dx, dy, duration=MOVE_DURATION)
    time.sleep(ACTION_DELAY)
    pyautogui.mouseUp(button="left")
    time.sleep(ACTION_DELAY)


def swap_and_back(src: str, dst: str) -> None:
    """Move src -> dst, then dst -> src, leaving items in original slots."""
    move_item(src, dst)
    time.sleep(BACK_DELAY)
    move_item(dst, src)


def do_swap() -> None:
    """Perform the configured swap passes and restore cursor position."""
    if not _lock.acquire(blocking=False):
        # Prevent overlapping runs when hotkey is held/repeated.
        return
    # Remember cursor position so we can restore it after the swap.
    orig_x, orig_y = pyautogui.position()
    try:
        for pass_pairs in SWAP_PASSES:
            # Move all items to backpack first.
            for src, dst in pass_pairs:
                move_item(src, dst)
            time.sleep(BACK_DELAY)
            # Move them back to original slots.
            for src, dst in reversed(pass_pairs):
                move_item(dst, src)
    finally:
        # Restore cursor so the player doesn't lose aim/mouse position.
        try:
            pyautogui.moveTo(orig_x, orig_y)
        except Exception:
            pass
        _lock.release()


def print_mouse_position() -> None:
    x, y = pyautogui.position()
    print(f"Mouse position: ({x}, {y})")


def print_settings() -> None:
    print()
    print("Current settings:")
    print(f"  [1] Trigger hotkey:     {HOTKEY}")
    print(f"  [2] Calibrate hotkey:   {CALIBRATION_HOTKEY}")
    print(f"  [3] Exit hotkey:        {EXIT_HOTKEY}")
    print(f"  [4] Action delay (sec): {ACTION_DELAY}")
    print(f"  [5] Move duration (sec):{MOVE_DURATION}")
    print(f"  [6] Back delay (sec):   {BACK_DELAY}")
    print(f"  Config file: {CFG.get('config_path')}")
    print()


def prompt_hotkey(label: str, current: str) -> str:
    print(f"{label} (current: {current})")
    print("  Examples: F8, F9, CTRL+F8, ALT+F1, SHIFT+F6")
    raw = input("  New value (Enter to keep current): ").strip()
    if not raw:
        return current
    # Validate
    parse_hotkey(raw)  # raises on invalid
    return raw.upper()


def settings_menu(cfg: dict) -> dict:
    while True:
        apply_config(cfg)
        print_settings()
        print("Choose an option:")
        print("  1 - Change trigger hotkey")
        print("  2 - Change calibration hotkey")
        print("  3 - Change exit hotkey")
        print("  4 - Change action delay")
        print("  5 - Change move duration")
        print("  6 - Change back delay")
        print("  7 - Show slot coordinates")
        print("  8 - Reset to defaults")
        print("  S - Save settings")
        print("  0 - Back")
        choice = input("> ").strip().lower()

        try:
            if choice == "1":
                cfg["hotkey"] = prompt_hotkey("Trigger hotkey", cfg["hotkey"])
            elif choice == "2":
                cfg["calibration_hotkey"] = prompt_hotkey("Calibration hotkey", cfg["calibration_hotkey"])
            elif choice == "3":
                cfg["exit_hotkey"] = prompt_hotkey("Exit hotkey", cfg["exit_hotkey"])
            elif choice == "4":
                raw = input(f"Action delay in seconds (current {cfg['action_delay']}): ").strip()
                if raw:
                    cfg["action_delay"] = max(0.0, float(raw))
            elif choice == "5":
                raw = input(f"Move duration in seconds (current {cfg.get('move_duration', 0.02)}): ").strip()
                if raw:
                    cfg["move_duration"] = max(0.0, float(raw))
            elif choice == "6":
                raw = input(f"Back delay in seconds (current {cfg['back_delay']}): ").strip()
                if raw:
                    cfg["back_delay"] = max(0.0, float(raw))
            elif choice == "7":
                print("Slots (name: x, y):")
                for k, v in cfg["slots"].items():
                    print(f"  {k}: {v[0]}, {v[1]}")
                print("To change coordinates, edit the config file or recreate it by deleting it and restarting.")
            elif choice == "8":
                confirm = input("Reset all settings to defaults? (y/n): ").strip().lower()
                if confirm == "y":
                    keep_path = cfg.get("config_path")
                    cfg = normalize_config({})
                    cfg["config_path"] = keep_path
                    print("Defaults restored (not saved yet).")
            elif choice == "s":
                save_config(cfg)
            elif choice == "0":
                return cfg
            else:
                print("Unknown option.")
        except Exception as e:
            print(f"Error: {e}")

        # Prevent duplicate hotkeys (would conflict).
        binds = [str(cfg.get("hotkey", "")).upper(), str(cfg.get("calibration_hotkey", "")).upper(), str(cfg.get("exit_hotkey", "")).upper()]
        if len(set(binds)) != len(binds):
            print("Warning: hotkeys must be different. Reverting last change is recommended.")

        # Auto-save after changes to keep things simple for users.
        try:
            save_config(cfg)
        except Exception as e:
            print(f"Warning: could not save config: {e}")
    return cfg


def run_hotkey_loop() -> None:
    # Use Win32 RegisterHotKey instead of the 'keyboard' library.
    # This does not require admin and works without low-level driver hooks.
    register_hotkey(1, HOTKEY)
    register_hotkey(2, CALIBRATION_HOTKEY)
    register_hotkey(3, EXIT_HOTKEY)

    print("Ready. Waiting for hotkey...")
    print(f"(Trigger={HOTKEY}, Calibrate={CALIBRATION_HOTKEY}, Exit={EXIT_HOTKEY})")
    try:
        msg = ctypes.wintypes.MSG()
        while ctypes.windll.user32.GetMessageW(ctypes.byref(msg), None, 0, 0) != 0:
            if msg.message == WM_HOTKEY:
                if msg.wParam == 1:
                    # Run swap in a worker thread so the message loop stays responsive.
                    threading.Thread(target=do_swap, daemon=True).start()
                elif msg.wParam == 2:
                    print_mouse_position()
                elif msg.wParam == 3:
                    print("Exiting.")
                    break
            ctypes.windll.user32.TranslateMessage(ctypes.byref(msg))
            ctypes.windll.user32.DispatchMessageW(ctypes.byref(msg))
    finally:
        ctypes.windll.user32.UnregisterHotKey(None, 1)
        ctypes.windll.user32.UnregisterHotKey(None, 2)
        ctypes.windll.user32.UnregisterHotKey(None, 3)


def main() -> None:
    cfg = load_config()
    apply_config(cfg)

    while True:
        print()
        print("=== Dota 2 Backpack Swap ===")
        print(f"  Trigger:     {HOTKEY}")
        print(f"  Calibrate:   {CALIBRATION_HOTKEY} (prints mouse position)")
        print(f"  Exit:        {EXIT_HOTKEY}")
        print(f"  Config:      {CFG.get('config_path')}")
        print()
        print("  [Enter] Start")
        print("  [1]     Change binds / settings")
        print("  [2]     Show slot coordinates")
        print("  [0]     Quit")
        choice = input("> ").strip().lower()

        if choice in ("", "start", "s", "y"):
            apply_config(cfg)
            try:
                run_hotkey_loop()
            except OSError as e:
                # Common case: hotkey already registered by another app.
                print(f"Hotkey registration error: {e}")
                print("Change the bind in settings and try again.")
                continue
            except Exception as e:
                print(f"Error: {e}")
                continue
            # After exit hotkey, return to menu so user can restart/change binds.
            continue
        elif choice == "1":
            cfg = settings_menu(cfg)
            apply_config(cfg)
        elif choice == "2":
            print("Slots (name: x, y):")
            for k, v in CFG["slots"].items():
                print(f"  {k}: {v[0]}, {v[1]}")
        elif choice in ("0", "q", "quit", "exit"):
            print("Bye.")
            return
        else:
            print("Unknown option.")


if __name__ == "__main__":
    main()
