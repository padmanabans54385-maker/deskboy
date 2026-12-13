"""Settings and helpers shared by the pet (deskboy.py) and the settings app (studio.py)."""
import getpass
import json
import os
import subprocess
import sys
import time
from pathlib import Path

IS_WINDOWS = sys.platform == "win32"
HERE = Path(__file__).resolve().parent
if IS_WINDOWS:
    CONFIG_HOME = Path(os.environ.get("APPDATA", Path.home() / "AppData" / "Roaming"))
else:
    CONFIG_HOME = Path(os.environ.get("XDG_CONFIG_HOME", Path.home() / ".config"))
CONFIG = CONFIG_HOME / "deskboy" / "config.json"
AUTOSTART = CONFIG_HOME / "autostart" / "deskboy.desktop"
SOCKET = f"deskboy-{getpass.getuser() if IS_WINDOWS else os.getuid()}"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
COMMANDS = ("come", "chase", "play", "dance", "jump", "stretch", "soldier", "sit", "sleep",
            "wake", "remind", "quit")

ACTIVITIES = (("walk", "Walk around"), ("run", "Run"), ("jump", "Jump"), ("sit", "Sit down"),
              ("stretch", "Stretch"), ("dance", "Dance"), ("play", "Play ball"),
              ("sleep", "Take naps"), ("soldier", "Play soldier"))

DEFAULTS = {
    # look
    "pet_name": "Deskboy", "scale": 0.8, "opacity": 100, "shirt": "",
    "bubble_color": "#fffaf2", "ball_color": "#e8622c",
    # behaviour
    "activity": 50, "speed": 100, "jump_power": 100, "chase": True,
    **{f"allow_{k}": k != "soldier" for k, _ in ACTIVITIES},
    # talking
    "your_name": "", "chatter": True, "chatter_minutes": 3,
    "phrases": ["What are you doing?", "I'm bored...", "Stretch your back!", "It's cozy in here.",
                "Are you done yet?", "I like your desktop."],
    "reminder_on": False, "reminder_minutes": 45, "reminder_text": "Drink some water!",
    # desktop
    "quiet": False, "hide_fullscreen": True, "floor_offset": 0,
    "roam_left": 0, "roam_right": 100,
    "night_sleep": False, "night_start": 23, "night_end": 7,
}

LIMITS = {"scale": (0.4, 1.6), "opacity": (30, 100), "activity": (0, 100), "speed": (40, 200),
          "jump_power": (40, 200), "chatter_minutes": (1, 60), "reminder_minutes": (1, 240),
          "floor_offset": (-300, 600), "roam_left": (0, 90), "roam_right": (10, 100),
          "night_start": (0, 23), "night_end": (0, 23)}


def _valid(key, value):
    """The value in the type of the default, clamped; or the default if it is junk."""
    default = DEFAULTS[key]
    if isinstance(default, bool):
        return value if isinstance(value, bool) else default
    if isinstance(default, (int, float)):
        if isinstance(value, bool) or not isinstance(value, (int, float)) or value != value:
            return default
        lo, hi = LIMITS[key]
        return type(default)(max(lo, min(hi, value)))
    if isinstance(default, list):
        return [str(v)[:80] for v in value][:40] if isinstance(value, list) else list(default)
    return value[:80] if isinstance(value, str) else default


def load_config():
    try:
        saved = json.loads(CONFIG.read_text())
        assert isinstance(saved, dict)
    except (OSError, ValueError, AssertionError):
        saved = {}
    return {k: _valid(k, saved.get(k, d)) for k, d in DEFAULTS.items()}


def update_config(**changes):
    """Change some settings without overwriting what the other program changed."""
    cfg = load_config()
    cfg.update({k: _valid(k, v) for k, v in changes.items()})
    try:
        CONFIG.parent.mkdir(parents=True, exist_ok=True)
        tmp = CONFIG.with_suffix(f".{os.getpid()}.tmp")
        tmp.write_text(json.dumps(cfg, indent=1))
        for attempt in range(5):        # Windows refuses while the other program is reading
            try:
                os.replace(tmp, CONFIG)
                break
            except PermissionError:
                if attempt == 4:
                    raise
                time.sleep(0.05)
    except OSError as e:
        print(f"Could not save settings: {e}", file=sys.stderr)
    return cfg


def config_stamp():
    try:
        return CONFIG.stat().st_mtime_ns
    except OSError:
        return 0


def command_line(pet):
    """How to start the pet (or the settings window) from this copy of the program."""
    if getattr(sys, "frozen", False):           # the Windows .exe holds both
        return [sys.executable] + (["--pet"] if pet else [])
    return [sys.executable, str(HERE / ("deskboy.py" if pet else "studio.py"))]


def spawn(pet):
    """Start a program that keeps running after the one that started it closes."""
    options = dict(stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                   env=dict(os.environ, PYINSTALLER_RESET_ENVIRONMENT="1"), cwd=str(Path.home()))
    if IS_WINDOWS:
        options["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
    else:
        options["start_new_session"] = True
    subprocess.Popen(command_line(pet), **options)


def autostart_enabled():
    if not IS_WINDOWS:
        return AUTOSTART.exists()
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.QueryValueEx(key, "Deskboy")
        return True
    except OSError:
        return False


def set_autostart(on):
    command = " ".join(f'"{part}"' if part != "--pet" else part for part in command_line(pet=True))
    if IS_WINDOWS:
        import winreg
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            if on:
                winreg.SetValueEx(key, "Deskboy", 0, winreg.REG_SZ, command)
            else:
                try:
                    winreg.DeleteValue(key, "Deskboy")
                except FileNotFoundError:
                    pass
    elif not on:
        AUTOSTART.unlink(missing_ok=True)
    else:
        AUTOSTART.parent.mkdir(parents=True, exist_ok=True)
        AUTOSTART.write_text("[Desktop Entry]\nType=Application\nName=Deskboy\n"
                             f"Exec={command}\nTerminal=false\n")


def tint_shirt(img, layer_path, color):
    """img with the shirt recoloured. `layer_path` is the grey shirt cut-out for that frame."""
    from PyQt5.QtCore import Qt
    from PyQt5.QtGui import QColor, QImage, QPainter
    layer = QImage(str(layer_path))
    if not color or layer.isNull():
        return img
    layer = layer.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    painted = QImage(layer)
    p = QPainter(painted)
    p.setCompositionMode(QPainter.CompositionMode_Multiply)
    p.fillRect(painted.rect(), QColor(color))
    p.setCompositionMode(QPainter.CompositionMode_DestinationIn)
    p.drawImage(0, 0, layer)
    p.end()
    out = img.convertToFormat(QImage.Format_ARGB32_Premultiplied)
    p = QPainter(out)
    p.drawImage(0, 0, painted)
    p.drawImage(0, 0, QImage(str(layer_path).replace(".png", "_dots.png")))
    p.end()
    return out
