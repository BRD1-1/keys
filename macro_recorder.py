#!/usr/bin/env python3
"""
Keyboard Macro Recorder
Records keystrokes and builds standalone auto-loop or single-run macro scripts.
"""

import json
import os
import sys
import time
import threading
from pathlib import Path

try:
    from pynput import keyboard
    from pynput.keyboard import Key, KeyCode, Controller
except ImportError:
    print("Error: pynput not installed. Run: pip install pynput")
    sys.exit(1)

STOP_KEY = Key.f8
STOP_KEY_NAME = "F8"

_controller = Controller()
_events: list[dict] = []
_recording = False
_last_time: float = 0.0
_stop_event = threading.Event()


def _key_to_dict(key) -> dict:
    if isinstance(key, KeyCode):
        return {"type": "keycode", "char": key.char, "vk": key.vk}
    return {"type": "special", "name": key.name}


def _dict_to_key(d: dict):
    if d["type"] == "keycode":
        if d.get("char"):
            return KeyCode.from_char(d["char"])
        return KeyCode.from_vk(d["vk"])
    return getattr(Key, d["name"])


def _on_press(key):
    global _last_time
    if key == STOP_KEY:
        _stop_event.set()
        return False
    now = time.time()
    delay = round(now - _last_time, 4) if _last_time else 0.0
    _last_time = now
    _events.append({"action": "press", "key": _key_to_dict(key), "delay": delay})


def _on_release(key):
    global _last_time
    if key == STOP_KEY:
        return False
    now = time.time()
    delay = round(now - _last_time, 4) if _last_time else 0.0
    _last_time = now
    _events.append({"action": "release", "key": _key_to_dict(key), "delay": delay})


def record() -> list[dict]:
    global _events, _last_time
    _events = []
    _last_time = 0.0
    _stop_event.clear()

    print(f"\n  Recording... Press {STOP_KEY_NAME} to stop.\n")
    listener = keyboard.Listener(on_press=_on_press, on_release=_on_release)
    listener.start()
    _stop_event.wait()
    listener.stop()
    listener.join()
    print(f"  Stopped. Captured {len(_events)} events.\n")
    return _events


def playback(events: list[dict]):
    for event in events:
        time.sleep(event["delay"])
        key = _dict_to_key(event["key"])
        if event["action"] == "press":
            _controller.press(key)
        else:
            _controller.release(key)


def save_recording(events: list[dict], path: str):
    with open(path, "w") as f:
        json.dump(events, f, indent=2)
    print(f"  Saved recording to {path}")


def load_recording(path: str) -> list[dict]:
    with open(path) as f:
        return json.load(f)


# ── Script templates ──────────────────────────────────────────────────────────

_SCRIPT_HEADER = '''\
#!/usr/bin/env python3
"""Auto-generated macro script — {mode} mode."""
import json, sys, time
try:
    from pynput.keyboard import Key, KeyCode, Controller
except ImportError:
    print("Error: pynput not installed. Run: pip install pynput")
    sys.exit(1)

_controller = Controller()
_EVENTS = {events_json}


def _dict_to_key(d):
    if d["type"] == "keycode":
        if d.get("char"):
            return KeyCode.from_char(d["char"])
        return KeyCode.from_vk(d["vk"])
    return getattr(Key, d["name"])


def run_macro():
    for event in _EVENTS:
        time.sleep(event["delay"])
        key = _dict_to_key(event["key"])
        if event["action"] == "press":
            _controller.press(key)
        else:
            _controller.release(key)

'''

_SINGLE_FOOTER = '''\
if __name__ == "__main__":
    print("Running macro once...")
    run_macro()
    print("Done.")
'''

_AUTO_FOOTER = '''\
if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Auto-loop macro")
    parser.add_argument("--delay", type=float, default=1.0,
                        help="Seconds to wait between loops (default: 1.0)")
    args = parser.parse_args()
    print(f"Running macro on loop (delay={args.delay}s). Close this window or press Ctrl+C to stop.")
    try:
        while True:
            run_macro()
            time.sleep(args.delay)
    except KeyboardInterrupt:
        print("\\nStopped.")
'''


def build_script(events: list[dict], mode: str, output_path: str, loop_delay: float = 1.0):
    """Generate a standalone Python macro script."""
    events_json = json.dumps(events, indent=2)
    header = _SCRIPT_HEADER.format(mode=mode, events_json=events_json)
    footer = _AUTO_FOOTER if mode == "auto" else _SINGLE_FOOTER
    script = header + footer

    with open(output_path, "w") as f:
        f.write(script)
    os.chmod(output_path, 0o755)
    print(f"  Built {mode} macro: {output_path}")
    if mode == "auto":
        print(f"  Run with: python3 {output_path} [--delay SECONDS]")
    else:
        print(f"  Run with: python3 {output_path}")


# ── CLI ───────────────────────────────────────────────────────────────────────

def _prompt_choice(prompt: str, choices: list[str]) -> str:
    choices_str = "/".join(choices)
    while True:
        answer = input(f"{prompt} [{choices_str}]: ").strip().lower()
        if answer in choices:
            return answer
        print(f"  Please enter one of: {choices_str}")


def _prompt_path(prompt: str, default: str) -> str:
    answer = input(f"{prompt} (default: {default}): ").strip()
    return answer if answer else default


def cmd_record():
    """Record a new macro and optionally build it immediately."""
    print("\n=== Record Macro ===")
    events = record()
    if not events:
        print("  No events captured. Aborting.")
        return

    save_path = _prompt_path("  Save recording as (.json)", "macro.json")
    save_recording(events, save_path)

    if _prompt_choice("  Build script now?", ["y", "n"]) == "y":
        cmd_build(events)


def cmd_build(events: list[dict] | None = None):
    """Build a macro script from a recording."""
    print("\n=== Build Macro Script ===")

    if events is None:
        src = _prompt_path("  Recording file (.json)", "macro.json")
        if not Path(src).exists():
            print(f"  File not found: {src}")
            return
        events = load_recording(src)
        print(f"  Loaded {len(events)} events from {src}")

    mode = _prompt_choice("  Mode", ["auto", "single"])
    default_out = f"macro_{mode}.py"
    output_path = _prompt_path("  Output script name (.py)", default_out)

    delay = 1.0
    if mode == "auto":
        raw = input("  Loop delay in seconds (default: 1.0): ").strip()
        if raw:
            try:
                delay = float(raw)
            except ValueError:
                print("  Invalid number, using 1.0s")

    build_script(events, mode, output_path, loop_delay=delay)


def cmd_play():
    """Load and immediately play back a recording."""
    print("\n=== Playback Macro ===")
    src = _prompt_path("  Recording file (.json)", "macro.json")
    if not Path(src).exists():
        print(f"  File not found: {src}")
        return
    events = load_recording(src)
    mode = _prompt_choice("  Mode", ["single", "auto"])

    if mode == "single":
        print("  Playing once...")
        playback(events)
        print("  Done.")
    else:
        raw = input("  Loop delay in seconds (default: 1.0): ").strip()
        delay = float(raw) if raw else 1.0
        print(f"  Looping (delay={delay}s). Press Ctrl+C to stop.")
        try:
            while True:
                playback(events)
                time.sleep(delay)
        except KeyboardInterrupt:
            print("\n  Stopped.")


def main_menu():
    print("\n╔══════════════════════════════╗")
    print("║   Keyboard Macro Recorder    ║")
    print("╠══════════════════════════════╣")
    print("║  1. Record new macro         ║")
    print("║  2. Build script from file   ║")
    print("║  3. Play back recording      ║")
    print("║  4. Quit                     ║")
    print("╚══════════════════════════════╝")

    while True:
        choice = input("\nChoice [1-4]: ").strip()
        if choice == "1":
            cmd_record()
        elif choice == "2":
            cmd_build()
        elif choice == "3":
            cmd_play()
        elif choice == "4":
            print("Bye.")
            break
        else:
            print("  Enter 1, 2, 3, or 4.")


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(
        description="Keyboard Macro Recorder — record, build, and play macros",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Commands (optional — omit for interactive menu):
  record               Record keystrokes and save to JSON
  build <file.json>    Build a script from a saved recording
  play  <file.json>    Play back a saved recording directly

Examples:
  python3 macro_recorder.py
  python3 macro_recorder.py record
  python3 macro_recorder.py build macro.json --mode auto --output macro_auto.py
  python3 macro_recorder.py play macro.json --mode single
        """,
    )
    sub = parser.add_subparsers(dest="cmd")

    sub.add_parser("record", help="Record a new macro")

    p_build = sub.add_parser("build", help="Build a script from a recording")
    p_build.add_argument("file", help="JSON recording file")
    p_build.add_argument("--mode", choices=["auto", "single"], default=None)
    p_build.add_argument("--output", default=None, help="Output .py filename")
    p_build.add_argument("--delay", type=float, default=1.0, help="Loop delay (auto mode)")

    p_play = sub.add_parser("play", help="Play back a recording")
    p_play.add_argument("file", help="JSON recording file")
    p_play.add_argument("--mode", choices=["single", "auto"], default="single")
    p_play.add_argument("--delay", type=float, default=1.0, help="Loop delay (auto mode)")

    args = parser.parse_args()

    if args.cmd == "record":
        cmd_record()
    elif args.cmd == "build":
        events = load_recording(args.file)
        mode = args.mode or _prompt_choice("  Mode", ["auto", "single"])
        out = args.output or f"macro_{mode}.py"
        build_script(events, mode, out, loop_delay=args.delay)
    elif args.cmd == "play":
        events = load_recording(args.file)
        if args.mode == "single":
            print("Playing once...")
            playback(events)
            print("Done.")
        else:
            print(f"Looping (delay={args.delay}s). Press Ctrl+C to stop.")
            try:
                while True:
                    playback(events)
                    time.sleep(args.delay)
            except KeyboardInterrupt:
                print("\nStopped.")
    else:
        main_menu()
