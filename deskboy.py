#!/usr/bin/env python3
"""Deskboy: a little boy who lives on your Linux desktop."""
import ctypes
import json
import math
import os
import random
import re
import signal
import subprocess
import sys
import time
from collections import OrderedDict
from ctypes import wintypes
from pathlib import Path

from core import (ACTIVITIES, COMMANDS, HERE, IS_WINDOWS, SOCKET, config_stamp, load_config,
                  spawn, tint_shirt, update_config)

# Free positioning needs X11. On Wayland sessions this runs through XWayland.
ON_WAYLAND = os.environ.get("XDG_SESSION_TYPE") == "wayland" or "WAYLAND_DISPLAY" in os.environ
if "DISPLAY" in os.environ and sys.platform != "win32":
    os.environ["QT_QPA_PLATFORM"] = "xcb"

from PyQt5.QtCore import Qt, QTimer, QPoint, QRectF, QPointF, QLockFile, QDir
from PyQt5.QtNetwork import QLocalServer
from PyQt5.QtGui import (QImage, QPainter, QPixmap, QBitmap, QCursor, QColor, QFont,
                         QFontMetrics, QPainterPath, QPen, QIcon, QRadialGradient)
from PyQt5.QtWidgets import QApplication, QWidget, QMenu, QSystemTrayIcon, QAction

FLAGS = (Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool
         | Qt.X11BypassWindowManagerHint | Qt.WindowDoesNotAcceptFocus)
GRAVITY = 1500.0
STRIDE = 57.0          # source pixels the boy covers in one walk cycle (keeps feet planted)


def windows_fullscreen():
    user32 = ctypes.windll.user32
    user32.GetForegroundWindow.restype = wintypes.HWND
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    user32.MonitorFromWindow.argtypes = [wintypes.HWND, wintypes.DWORD]

    class MonitorInfo(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("monitor", wintypes.RECT),
                    ("work", wintypes.RECT), ("flags", wintypes.DWORD)]

    hwnd = user32.GetForegroundWindow()
    if not hwnd:
        return False
    hwnd = wintypes.HWND(hwnd)
    name = ctypes.create_unicode_buffer(64)
    user32.GetClassNameW(hwnd, name, 64)
    if name.value in ("Progman", "WorkerW", "Shell_TrayWnd", "#32769",     # desktop, taskbar,
                      "Windows.UI.Core.CoreWindow", "XamlExplorerHostIslandWindow"):    # Start, Alt-Tab
        return False
    # A window with a title bar is only maximised (it covers the screen if the taskbar auto-hides)
    if user32.GetWindowLongW(hwnd, -16) & 0x00C00000 == 0x00C00000:
        return False
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    if pid.value == os.getpid():
        return False
    rect, info = wintypes.RECT(), MonitorInfo()
    info.size = ctypes.sizeof(info)
    if not user32.GetWindowRect(hwnd, ctypes.byref(rect)):
        return False
    if not user32.GetMonitorInfoW(user32.MonitorFromWindow(hwnd, 2), ctypes.byref(info)):
        return False
    m = info.monitor
    return (rect.left <= m.left and rect.top <= m.top
            and rect.right >= m.right and rect.bottom >= m.bottom)


class Art:
    def __init__(self, shirt=""):
        meta = json.loads((HERE / "frames/frames.json").read_text())
        self.w, self.h = meta["canvas"]
        self.ax, self.ay = meta["anchor"]
        self.img, self.head = {}, {}
        for name, count in meta["anims"].items():
            self.img[name] = [QImage(str(HERE / f"frames/{name}_{i}.png")) for i in range(count)]
            if any(i.isNull() for i in self.img[name]):
                raise SystemExit(f"Missing frames for '{name}'. Run build_frames.py.")
            self.head[name] = [self._head(i) for i in self.img[name]]
        self.plain = dict(self.img)
        self.wear(shirt)

    def wear(self, shirt):
        self.img = {name: [tint_shirt(im, HERE / f"frames/shirt/{name}_{i}.png", shirt)
                           for i, im in enumerate(frames)] for name, frames in self.plain.items()}

    def _head(self, img):
        """(dx, dy) of the top of the head relative to the feet, in source pixels."""
        for y in range(0, img.height(), 2):
            xs = [x for x in range(0, img.width(), 3) if img.pixelColor(x, y).alpha() > 128]
            if len(xs) > 3:
                return (sum(xs) / len(xs) - self.ax, y - self.ay)
        return (0, -160)


class Sprite(QWidget):
    """A window that is only as solid as the picture painted in it."""

    def __init__(self, clickthrough=False):
        flags = FLAGS | (Qt.WindowTransparentForInput if clickthrough else Qt.Widget)
        super().__init__(None, flags | Qt.NoDropShadowWindowHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setFocusPolicy(Qt.NoFocus)
        self.pix = None

    def present(self, pix, mask, x, y):
        if pix is not self.pix:
            self.pix = pix
            size = pix.size() / pix.devicePixelRatio()
            if self.size() != size:
                self.setFixedSize(size)
            if not IS_WINDOWS:          # Windows already passes clicks through clear pixels
                self.setMask(mask)
            self.update()
        if self.pos() != QPoint(x, y):
            self.move(x, y)

    def paintEvent(self, _):
        if self.pix:
            p = QPainter(self)
            p.setCompositionMode(QPainter.CompositionMode_Source)
            p.drawPixmap(0, 0, self.pix)


def with_mask(img):
    mask = QBitmap.fromImage(img.createAlphaMask(Qt.ThresholdDither | Qt.ThresholdAlphaDither))
    return QPixmap.fromImage(img), mask


def blank(w, h):
    # draw at the screen's real resolution so he stays sharp on scaled displays
    dpr = QApplication.instance().devicePixelRatio() if IS_WINDOWS else 1.0
    img = QImage(max(1, round(w * dpr)), max(1, round(h * dpr)), QImage.Format_ARGB32_Premultiplied)
    img.setDevicePixelRatio(dpr)
    img.fill(Qt.transparent)
    return img


class PetWindow(Sprite):
    def __init__(self, boy):
        super().__init__()
        self.boy = boy
        self.setMouseTracking(True)
        self.setCursor(Qt.OpenHandCursor)

    def mousePressEvent(self, e):
        self.boy.press(e)

    def mouseMoveEvent(self, e):
        self.boy.motion(e)

    def mouseReleaseEvent(self, e):
        self.boy.release(e)

    def mouseDoubleClickEvent(self, e):
        if e.button() == Qt.LeftButton:
            self.boy.start_chase(by_user=True)

    def contextMenuEvent(self, e):
        self.boy.popup(e.globalPos())


class Boy:
    def __init__(self, app):
        self.app = app
        self.cfg = load_config()
        self.art = Art(self.cfg["shirt"])
        self.win = PetWindow(self)
        self.fx = Sprite(clickthrough=True)
        self.ball_win = Sprite(clickthrough=True)
        self.cache = OrderedDict()
        self.particles = []                    # [kind, x, y, vx, vy, age, life]
        self.bubble, self.bubble_until = "", 0.0
        self.ball = None
        self.hidden = False
        self._menu = None

        scr = app.primaryScreen().availableGeometry()
        self.x = float(random.randint(scr.left() + 150, max(scr.left() + 151, scr.right() - 150)))
        self.y = float(scr.bottom() - 150)     # he hops in from just above the floor
        self.vx = self.vy = 0.0
        self.face = 1
        self.sx = self.sy = 1.0
        self.rot = 0.0
        self.anim, self.frame = "air", 0
        self.energy = 85.0
        self.state, self.t, self.dur = "fall", 0.0, 0.0
        self.data = {}
        self.now = time.monotonic()
        self.cursor = QCursor.pos()
        self.cursor_still_since = self.now
        self.cursor_speed = 0.0
        self.last_chase = self.now
        self.clicks = []
        self.pressed = None
        self.pet_score = 0.0
        self.next_thought = self.now + 45

        self.timer = QTimer()
        self.timer.timeout.connect(self.tick)
        self.timer.start(16)
        self.keep_top = QTimer()
        self.keep_top.timeout.connect(self.stay_on_top)
        self.keep_top.start(2000)
        self.make_tray()
        self.apply_opacity()
        self.draw()
        self.win.show()

        self.stamp = config_stamp()
        self.watch = QTimer()
        self.watch.timeout.connect(self.reload)
        self.watch.start(300)
        self.next_reminder = self.now + self.cfg["reminder_minutes"] * 60
        self.pending_reminder = False
        self.server = QLocalServer()
        QLocalServer.removeServer(SOCKET)       # safe: we hold the single-instance lock
        self.server.setSocketOptions(QLocalServer.UserAccessOption)
        self.server.listen(SOCKET)
        self.server.newConnection.connect(self.accept)

    # ------------------------------------------------------------ geometry
    @property
    def s(self):
        return float(self.cfg["scale"])

    def screen_for(self, x):
        screens = self.app.screens()
        inside = [s for s in screens if s.geometry().left() <= x <= s.geometry().right()]
        if inside:
            return min(inside, key=lambda s: abs(s.geometry().bottom() - self.y))
        return self.app.primaryScreen()

    def floor(self, x=None):
        g = self.screen_for(self.x if x is None else x).availableGeometry()
        return float(g.bottom() + 1 - self.cfg["floor_offset"])

    def span(self):
        screens = self.app.screens()
        m = 45 * self.s
        return (min(s.availableGeometry().left() for s in screens) + m,
                max(s.availableGeometry().right() for s in screens) - m)

    def clamp(self, x):
        lo, hi = self.span()
        return max(lo, min(hi, x))

    def roam(self):
        """The part of the desktop he wanders in when left alone."""
        lo, hi = self.span()
        a = min(self.cfg["roam_left"], self.cfg["roam_right"] - 10)
        return lo + (hi - lo) * a / 100, lo + (hi - lo) * self.cfg["roam_right"] / 100

    # ------------------------------------------------------------ state
    def go(self, state, dur=0.0, **data):
        if self.state == "play" and state != "play":
            self.end_play()
        self.state, self.t, self.dur, self.data = state, 0.0, dur, data
        self.sx = self.sy = 1.0
        self.rot = 0.0

    def say(self, text, seconds=2.5, important=False):
        if important or (self.cfg["chatter"] and not self.cfg["quiet"]):
            self.bubble, self.bubble_until = text, self.now + seconds

    def walk_to(self, x=None, run=False):
        if x is None:
            lo, hi = self.roam()
            if run or not lo <= self.x <= hi:
                x = random.uniform(lo, hi)
            else:
                x = max(lo, min(hi, self.x + random.choice((-1, 1)) * random.uniform(120, 600)))
        x = self.clamp(x)
        self.go("run" if run else "walk", target=x, dist=0.0)

    def jump(self, height=None, vx=0.0, then=None):
        height = (height or random.uniform(70, 160) * self.s) * self.cfg["jump_power"] / 100
        self.go("crouch", 0.13, vy=-math.sqrt(2 * GRAVITY * max(20, height)), vx=vx, then=then)

    def sit(self, dur=None):
        self.go("sit", dur or random.uniform(8, 20), pose=0, next=self.now)

    def sleep(self, dur=None):
        self.go("liedown", 0.7, sleep_for=dur or random.uniform(30, 90))

    def stretch(self):
        self.go("stretch", 3.6)
        if random.random() < 0.6:
            self.say("*yaaawn*", 2)

    def dance(self):
        self.go("dance", random.uniform(5, 9))
        self.say(random.choice(("La la laa~", "Watch this!", "My song!")), 2)

    def soldier(self):
        self.go("soldier", 4.5)
        self.say("Pew pew!", 2.5)

    def cheer(self, text=None):
        if text:
            self.say(text)
        self.go("cheer", 1.4)

    def play(self):
        lo, hi = self.span()
        bx = self.clamp(self.x + self.face * 140 * self.s)
        if abs(bx - self.x) < 60:
            bx = self.clamp(self.x - self.face * 140 * self.s)
        self.go("play", 18.0, kicks=0, wait=0.6)
        self.ball = {"x": bx, "y": self.floor(bx) - 200 * self.s, "vx": 0.0, "vy": 0.0, "a": 0.0}
        self.say("Ball!", 1.5)

    def end_play(self):
        self.ball = None
        self.ball_win.hide()

    def start_chase(self, by_user=False):
        if not by_user and (not self.cfg["chase"] or self.cfg["quiet"]):
            return
        if self.state in ("drag", "fall"):
            return
        if self.state == "air":                 # finish the jump first, then give chase
            self.data["then"] = "chase"
            return
        self.last_chase = self.now
        self.go("chase", random.uniform(9, 16), dist=0.0, caught=0)
        self.say(random.choice(("I'm gonna catch it!", "Wait for me!", "Come here, arrow!")), 1.8)

    def come_here(self):
        self.walk_to(QCursor.pos().x(), run=True)
        self.say("Coming!", 1.5)

    @property
    def pace(self):
        return self.cfg["speed"] / 100

    def is_night(self):
        start, end, hour = self.cfg["night_start"], self.cfg["night_end"], time.localtime().tm_hour
        return start <= hour < end if start < end else hour >= start or hour < end

    def decide(self):
        """Pick the next thing to do, the way a kid with limited batteries would."""
        if self.cfg["quiet"]:
            corner = self.roam()[1] - 10
            if abs(self.x - corner) > 30:
                self.walk_to(corner)
            elif random.random() < 0.6 and self.cfg["allow_sleep"]:
                self.sleep(120)
            else:
                self.sit(40)
            return
        if self.cfg["night_sleep"] and self.is_night():
            self.sleep(600)
            return
        hour = time.localtime().tm_hour
        tired = max(0.0, (50 - self.energy) / 50)
        night = 1.0 if hour >= 23 or hour < 6 else 0.0
        lively = self.cfg["activity"] / 50            # 0 calm .. 2 bouncing off the walls
        calm = 2.2 - lively
        options = {
            "walk": (self.walk_to, 30 * (0.3 + 0.7 * lively)),
            "run": (lambda: self.walk_to(run=True), 12 * (1 - tired) * lively),
            "sit": (self.sit, (10 + 25 * tired) * calm),
            "jump": (self.jump, 8 * (1 - tired) * lively),
            "stretch": (self.stretch, 6),
            "dance": (self.dance, 6 * (1 - tired) * lively),
            "play": (self.play, 6 * (1 - tired) * lively),
            "soldier": (self.soldier, 4 * (1 - tired) * lively),
            "sleep": (self.sleep, (2 + 45 * tired + 8 * night) * calm),
        }
        choices = [v for k, v in options.items() if self.cfg[f"allow_{k}"]]
        choices.append((lambda: self.go("idle", random.uniform(2, 6)), 18 * calm))
        if self.cfg["chase"] and self.now - self.last_chase > 90:
            choices.append((self.start_chase, 7 * (1 - tired) * lively))
        pick = random.uniform(0, sum(w for _, w in choices))
        for action, w in choices:
            pick -= w
            if pick <= 0:
                action()
                return

    # ------------------------------------------------------------ update
    def tick(self):
        now = time.monotonic()
        dt = min(0.05, now - self.now)
        if self.state == "sleep":
            dt = min(0.2, now - self.now)
        self.now = now
        self.t += dt
        self.watch_cursor(dt)
        if self.hidden:
            return
        self.check_reminder()
        getattr(self, "do_" + self.state)(dt)
        self.physics_ground()
        self.update_ball(dt)
        self.update_particles(dt)
        self.draw()
        self.draw_fx()
        wanted = 80 if self.state == "sleep" else 16
        if self.timer.interval() != wanted:
            self.timer.setInterval(wanted)

    def watch_cursor(self, dt):
        c = QCursor.pos()
        d = math.hypot(c.x() - self.cursor.x(), c.y() - self.cursor.y())
        self.cursor_speed = self.cursor_speed * 0.9 + (d / max(dt, 0.001)) * 0.1
        if d > 3:
            away = self.now - self.cursor_still_since
            self.cursor_still_since = self.now
            if away > 240 and self.state == "sleep":
                self.wake("Oh! You're back!")
        self.cursor = c
        self.pet_score = max(0.0, self.pet_score - dt * 120)
        away = self.now - self.cursor_still_since
        if away > 240 and self.state in ("idle", "sit") and not ON_WAYLAND and self.cfg["allow_sleep"]:
            self.sleep(3600)
        # curiosity: a fast-moving cursor near him is irresistible
        if (self.state in ("idle", "walk") and self.cursor_speed > 1400
                and self.now - self.last_chase > 60
                and math.hypot(c.x() - self.x, c.y() - self.y) < 300 and random.random() < 0.02):
            self.start_chase()
        if self.now > self.next_thought and self.state in ("idle", "sit"):
            gap = self.cfg["chatter_minutes"] * 60
            self.next_thought = self.now + random.uniform(0.7, 1.3) * gap
            lines = [p for p in self.cfg["phrases"] if p.strip()]
            if lines:
                self.say(random.choice(lines).replace("{name}", self.cfg["your_name"] or "friend"), 3.5)

    def check_reminder(self):
        if not self.cfg["reminder_on"]:
            return
        if self.now >= self.next_reminder:
            self.next_reminder = self.now + self.cfg["reminder_minutes"] * 60
            self.pending_reminder = True
        if self.pending_reminder and self.state not in ("drag", "fall", "air", "crouch"):
            self.pending_reminder = False
            self.remind()

    def remind(self):
        self.go("cheer", 6)
        self.say(self.cfg["reminder_text"] or "Time for a break!", 8, important=True)

    def physics_ground(self):
        """Keep him on whatever floor is under him (screens can differ in height)."""
        if self.state in ("drag", "fall", "air"):
            return
        floor = self.floor()
        if floor - self.y > 4:
            self.vx, self.vy = 0.0, 0.0
            self.go("fall")
        else:
            self.y = floor

    def move_toward(self, target, speed, dt):
        dx = target - self.x
        step = min(abs(dx), speed * dt)
        if abs(dx) > 1:
            self.face = 1 if dx > 0 else -1
        self.x = self.clamp(self.x + self.face * step)
        return step

    def do_idle(self, dt):
        self.anim, self.frame = "idle", 0
        self.sy = 1 + 0.012 * math.sin(self.t * 2.6)
        if 1.6 < self.t % 7 < 2.6:
            self.anim = "peek"
        elif self.t % 5 > 4.2:
            self.frame = 2
        if self.t > self.dur:
            self.decide()

    def do_walk(self, dt):
        self.energy -= 0.25 * dt
        self.data["dist"] += self.move_toward(self.data["target"], 62 * self.s * self.pace, dt)
        self.anim = "walk"
        self.frame = int(self.data["dist"] / (STRIDE * self.s) * 12) % 12
        if abs(self.data["target"] - self.x) < 2:
            self.go("idle", random.uniform(0.8, 3))

    def do_run(self, dt):
        self.energy -= 1.2 * dt
        self.data["dist"] += self.move_toward(self.data["target"], 250 * self.s * self.pace, dt)
        self.anim = "run"
        self.frame = int(self.data["dist"] / (19 * self.s)) % 8
        if abs(self.data["target"] - self.x) < 3:
            self.go("skid", 0.25)

    def do_skid(self, dt):
        self.anim, self.frame = "crouch", 0
        self.rot = -8 * self.face * (1 - self.t / self.dur)
        if self.t > self.dur:
            self.go("idle", random.uniform(1, 2.5))

    def do_crouch(self, dt):
        self.anim, self.frame = "crouch", 1
        k = math.sin(min(1, self.t / self.dur) * math.pi / 2)
        self.sx, self.sy = 1 + 0.08 * k, 1 - 0.1 * k
        if self.t > self.dur:
            self.vx, self.vy = self.data["vx"], self.data["vy"]
            self.energy -= 1
            self.go("air", then=self.data["then"])

    def do_air(self, dt):
        self.anim = "air"
        self.frame = 0 if self.vy < 0 else 1
        stretch = min(0.08, abs(self.vy) / 6000)
        self.sx, self.sy = 1 - stretch * 0.6, 1 + stretch
        if abs(self.vx) > 5:
            self.face = 1 if self.vx > 0 else -1
        self.vy += GRAVITY * dt
        self.x = self.clamp(self.x + self.vx * dt)
        self.y += self.vy * dt
        floor = self.floor()
        if self.vy > 0 and self.y >= floor:
            self.y = floor
            self.go("land", 0.2, then=self.data.get("then"), hard=False)

    def do_fall(self, dt):
        self.anim, self.frame = "air", int(self.t * 6) % 2
        self.vy = min(1800, self.vy + GRAVITY * dt)
        self.vx *= 0.995
        self.x += self.vx * dt
        self.y += self.vy * dt
        self.rot = max(-22, min(22, self.vx * 0.025))
        lo, hi = self.span()
        if not lo <= self.x <= hi:
            self.x, self.vx = self.clamp(self.x), -self.vx * 0.55
        floor = self.floor()
        if self.vy > 0 and self.y >= floor:
            self.y = floor
            self.go("land", 0.28, hard=self.vy > 1100, then=None)

    def do_land(self, dt):
        self.anim, self.frame = "crouch", 0
        k = 1 - min(1, self.t / self.dur)
        self.sx, self.sy = 1 + 0.18 * k, 1 - 0.2 * k
        if self.t > self.dur:
            self.vx = self.vy = 0.0
            if self.data["hard"]:
                self.say(random.choice(("Oof!", "Ow ow ow...", "Hey! Not so hard!")))
                self.go("dizzy", 2.2)
            elif self.data["then"] == "chase":
                self.go("chase", 6.0, dist=0.0, caught=1)
            else:
                self.go("idle", random.uniform(0.6, 2))

    def do_dizzy(self, dt):
        self.anim, self.frame = "scratch", 0
        self.rot = 4 * math.sin(self.t * 9) * max(0, 1 - self.t / self.dur)
        if self.t > self.dur:
            self.go("idle", 1.5)

    def do_sit(self, dt):
        if self.t < 0.18:
            self.anim, self.frame = "squat", 1
            return
        if self.now >= self.data["next"]:
            r = random.random()
            self.data["pose"] = ("think", 0) if r < 0.12 else ("scratch", 0) if r < 0.2 else ("sit", random.randrange(5))
            self.data["next"] = self.now + (random.uniform(2, 4) if self.data["pose"][0] != "sit" else random.uniform(0.7, 2.2))
        self.anim, self.frame = self.data["pose"] or ("sit", 0)
        self.sy = 1 + 0.01 * math.sin(self.t * 2.2)
        self.energy = min(100, self.energy + 0.8 * dt)
        if self.t > self.dur:
            self.go("standup", 0.25, then=None)

    def do_standup(self, dt):
        self.anim, self.frame = "squat", 1
        if self.t > self.dur / 2:
            self.anim, self.frame = "crouch", 1
        if self.t > self.dur:
            if self.data.get("then") == "stretch":
                self.stretch()
            else:
                self.go("idle", random.uniform(0.5, 2))

    def do_liedown(self, dt):
        if self.t < 0.25:
            self.anim, self.frame = "crouch", 1
        else:
            self.anim, self.frame = "squat", 0
        if self.t > self.dur:
            self.go("sleep", self.data["sleep_for"], pose=random.randrange(6), next=self.now + 8)

    def do_sleep(self, dt):
        if self.now > self.data["next"]:
            self.data["pose"] = random.randrange(6)
            self.data["next"] = self.now + random.uniform(9, 20)
        self.anim, self.frame = "sleep", self.data["pose"]
        breath = math.sin(self.t * 1.7)
        self.sy, self.sx = 1 + 0.025 * breath, 1 - 0.008 * breath
        self.energy = min(100, self.energy + 2.0 * dt)
        if int(self.t / 1.4) != int((self.t - dt) / 1.4):
            hx, hy = self.head_point()
            self.particles.append(["z", hx, hy, 12 * self.face, -28, 0.0, 2.6])
        if self.t > self.dur:
            self.wake()

    def wake(self, text=None):
        self.go("standup", 0.5, then="stretch")
        if text:
            self.say(text)

    def do_stretch(self, dt):
        if self.t < 0.5:
            self.anim, self.frame = "dance", 4
        elif self.t < 1.2:
            self.anim, self.frame = "dance", 5
        elif self.t < 1.9:
            self.anim, self.frame = "dance", 6
        elif self.t < 3.1:
            self.anim, self.frame = "cheer", 0
            k = math.sin((self.t - 1.9) / 1.2 * math.pi)
            self.sx, self.sy = 1 - 0.04 * k, 1 + 0.08 * k
        else:
            self.anim, self.frame = "idle", 0
        if self.t > self.dur:
            self.go("idle", 1.5)

    def do_dance(self, dt):
        beat = int(self.t / 0.3)
        seq = (0, 1, 2, 3, 4, 5, 6, 5, 4, 3, 2, 1)
        self.anim, self.frame = "dance", seq[beat % len(seq)]
        if beat % 12 == 0 and beat:
            self.face = -self.face if int(beat / 12) % 2 else self.face
        hop = abs(math.sin(self.t / 0.3 * math.pi))
        self.sy, self.sx = 0.96 + 0.06 * hop, 1.03 - 0.04 * hop
        if int(self.t / 0.8) != int((self.t - dt) / 0.8):
            hx, hy = self.head_point()
            self.particles.append(["note", hx + random.uniform(-30, 30), hy + 10, random.uniform(-20, 20), -40, 0.0, 1.8])
        self.energy -= 0.6 * dt
        if self.t > self.dur:
            self.go("idle", 1.5)

    def do_soldier(self, dt):
        self.anim, self.frame = "soldier", int(self.t / 0.22) % 9
        if self.t > self.dur:
            self.cheer("I won!")

    def do_cheer(self, dt):
        self.anim, self.frame = "cheer", int(self.t / 0.22) % 2
        self.sy = 1 + 0.04 * abs(math.sin(self.t * 9))
        if self.t > self.dur:
            self.go("idle", 1.5)

    def do_play(self, dt):
        b = self.ball
        if b is None:
            self.go("idle", 1)
            return
        self.energy -= 0.7 * dt
        self.data["wait"] -= dt
        dx = b["x"] - self.x
        reach = 34 * self.s
        if self.data["wait"] > 0:
            if self.data.get("kicked", 0) > self.data["wait"]:
                self.anim, self.frame = "crouch", 0
                self.rot = 10 * self.face
            else:
                self.anim, self.frame, self.rot = "idle", 0, 0
        elif abs(dx) > reach:
            step = self.move_toward(b["x"], 190 * self.s * self.pace, dt)
            self.data["dist"] = self.data.get("dist", 0) + step
            self.anim, self.frame, self.rot = "run", int(self.data["dist"] / (19 * self.s)) % 8, 0
        elif b["y"] > self.floor(b["x"]) - 40 * self.s:
            lo, hi = self.span()
            away = self.face
            if (away > 0 and hi - b["x"] < 200) or (away < 0 and b["x"] - lo < 200):
                away = -away
            b["vx"], b["vy"] = away * random.uniform(220, 380), -random.uniform(300, 520)
            self.face = away
            self.data["kicks"] += 1
            self.data["wait"], self.data["kicked"] = 0.7, 0.5
        if self.data["kicks"] >= 5 or self.t > self.dur:
            self.cheer("Goal!")

    def do_chase(self, dt):
        c = self.cursor
        dx, dy = c.x() - self.x, self.y - c.y()
        gap = 58 * self.s
        self.energy -= 1.0 * dt
        if abs(dx) > gap + 14:
            side = 1 if dx > 0 else -1
            fast = abs(dx) > 110
            step = self.move_toward(c.x() - side * gap, (270 if fast else 80) * self.s * self.pace, dt)
            self.data["dist"] += step
            if fast:
                self.anim, self.frame = "run", int(self.data["dist"] / (19 * self.s)) % 8
            else:
                self.anim, self.frame = "walk", int(self.data["dist"] / (STRIDE * self.s) * 12) % 12
        else:
            if abs(dx) > 4:
                self.face = 1 if dx > 0 else -1
            self.anim, self.frame = "idle", 0
            head = 165 * self.s
            if dy > head and random.random() < dt * (1.6 if dy < head + 260 else 0.5):
                self.jump(min(260, dy - head * 0.5), vx=self.face * 25, then="chase")
                return
            if dy <= head and self.t > 3.5:       # head start: time to move the pointer away
                self.data["caught"] += dt * 3
                if self.data["caught"] > 2.4:
                    self.cheer(random.choice(("Gotcha!", "Caught you!", "I win!")))
                    return
        if self.t > self.dur:
            self.say("Phew... too fast!")
            self.sit(random.uniform(5, 9))

    def do_drag(self, dt):
        self.anim, self.frame = "air", int(self.t * 4) % 2
        self.data["swing"] *= 0.9
        self.rot = self.data["swing"] + 3 * math.sin(self.t * 7)

    # ------------------------------------------------------------ mouse
    def press(self, e):
        if e.button() == Qt.LeftButton:
            self.pressed = (e.globalPos(), self.x - e.globalX(), self.y - e.globalY())

    def motion(self, e):
        g = e.globalPos()
        if self.pressed and e.buttons() & Qt.LeftButton:
            start, ox, oy = self.pressed
            if self.state != "drag":
                if (g - start).manhattanLength() < 8:
                    return
                self.go("drag", swing=0.0, trail=[])
                self.win.setCursor(Qt.ClosedHandCursor)
                self.say(random.choice(("Whoaaa!", "Put me down!", "Wheee!")), 1.5)
            nx, ny = g.x() + ox, g.y() + oy
            self.data["swing"] = max(-30, min(30, self.data["swing"] + (self.x - nx) * 0.35))
            self.x, self.y = float(nx), float(ny)
            self.data["trail"] = (self.data["trail"] + [(time.monotonic(), nx, ny)])[-6:]
        elif not e.buttons():
            # petting: rubbing the pointer back and forth over him
            self.pet_score += 9
            if self.pet_score > 220 and self.state in ("idle", "sit", "walk", "dizzy"):
                self.pet_score = -200
                hx, hy = self.head_point()
                for i in range(5):
                    self.particles.append(["heart", hx + random.uniform(-35, 35), hy + random.uniform(0, 20),
                                           random.uniform(-10, 10), -random.uniform(30, 55), -i * 0.15, 1.8])
                self.sit(5)
                self.say("Hehe, that tickles!", 2)

    def release(self, e):
        if e.button() != Qt.LeftButton or not self.pressed:
            return
        self.pressed = None
        self.win.setCursor(Qt.OpenHandCursor)
        if self.state == "drag":
            trail = [p for p in self.data["trail"] if time.monotonic() - p[0] < 0.12]
            self.vx = self.vy = 0.0
            if len(trail) > 1:
                span = max(0.016, trail[-1][0] - trail[0][0])
                self.vx = max(-1400, min(1400, (trail[-1][1] - trail[0][1]) / span))
                self.vy = max(-1200, min(1200, (trail[-1][2] - trail[0][2]) / span))
            self.y = min(self.y, self.floor())
            self.go("fall")
        else:
            self.clicked()

    def clicked(self):
        self.clicks = [t for t in self.clicks if self.now - t < 2.5] + [self.now]
        if self.state in ("air", "crouch", "fall"):
            return
        if self.state in ("sleep", "liedown"):
            if len(self.clicks) < 2:
                self.say(random.choice(("Mmm... five more minutes...", "Zzz... huh?")), 2.5)
                self.data["next"] = self.now
            else:
                self.wake("Okay, okay! I'm up!")
            return
        if len(self.clicks) >= 4:
            self.clicks = []
            self.say("Stop poking me!", 2)
            lo, hi = self.span()
            self.walk_to(lo if self.x > (lo + hi) / 2 else hi, run=True)
            return
        random.choice((
            lambda: self.cheer(random.choice(("Hi!!", "Yay!", "You found me!"))),
            lambda: self.jump(110 * self.s),
            lambda: (self.go("idle", 2.5), self.say(random.choice(("Yes?", "Hello!", "Play with me?")))),
            self.dance,
        ))()
        if self.state in ("crouch",):
            self.say("Boing!", 1.2)

    # ------------------------------------------------------------ drawing
    def head_point(self):
        dx, dy = self.art.head[self.anim][self.frame]
        return self.x + dx * self.face * self.s, self.y + dy * self.s * self.sy

    def draw(self):
        s = self.s
        key = (self.anim, self.frame, self.face, round(self.sx, 2), round(self.sy, 2), int(self.rot / 2) * 2, s)
        cw, ch = int(self.art.w * s * 1.3), int(self.art.h * s * 1.35)
        ax, ay = cw // 2, ch - int(24 * s)
        hit = self.cache.get(key)
        if hit is None:
            img = blank(cw, ch)
            p = QPainter(img)
            p.setRenderHint(QPainter.SmoothPixmapTransform)
            p.translate(ax, ay)
            if key[5]:                                  # swing around the middle of the body
                p.translate(0, -80 * s)
                p.rotate(key[5])
                p.translate(0, 80 * s)
            p.scale(s * key[2] * key[3], s * key[4])
            p.drawImage(QPointF(-self.art.ax, -self.art.ay), self.art.img[self.anim][self.frame])
            p.end()
            hit = self.cache[key] = with_mask(img)
            if len(self.cache) > 400:
                self.cache.popitem(last=False)
        else:
            self.cache.move_to_end(key)
        self.win.present(hit[0], hit[1], int(round(self.x)) - ax, int(round(self.y)) - ay)

    def update_particles(self, dt):
        for p in self.particles:
            p[5] += dt
            if p[5] > 0:
                p[1] += p[3] * dt
                p[2] += p[4] * dt
        self.particles = [p for p in self.particles if p[5] < p[6]]

    def draw_fx(self):
        """Speech bubble, Zzz, hearts and music notes, in a click-through window."""
        talking = self.bubble and self.now < self.bubble_until
        if not talking and not self.particles:
            if self.fx.isVisible():
                self.fx.hide()
                self.fx.pix = None
            return
        W, H = 340, 230
        hx, hy = self.head_point()
        g = self.screen_for(self.x).geometry()
        left = int(max(g.left(), min(g.right() - W, hx - W / 2)))
        top = int(max(g.top(), hy - H + 30))
        img = blank(W, H)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        for kind, x, y, _, _, age, life in self.particles:
            if age < 0:
                continue
            x, y = x - left, y - top
            size = 13 + 9 * age / life
            if kind == "heart":
                path = QPainterPath(QPointF(x, y + size * 0.45))
                path.cubicTo(x - size, y - size * 0.3, x - size * 0.35, y - size * 0.8, x, y - size * 0.25)
                path.cubicTo(x + size * 0.35, y - size * 0.8, x + size, y - size * 0.3, x, y + size * 0.45)
            else:
                f = QFont("Sans Serif")
                f.setPixelSize(int(size * (1.3 if kind == "note" else 1.1)))
                f.setBold(True)
                path = QPainterPath()
                path.addText(x, y, f, "Z" if kind == "z" else "♪")
            color = {"heart": QColor("#ff4f7b"), "z": QColor("#8fb8ff"), "note": QColor("#ffd24a")}[kind]
            p.setPen(QPen(QColor("#2a1c22"), 3))
            p.drawPath(path)
            p.fillPath(path, color)
        if talking:
            f = QFont("Sans Serif")
            f.setPixelSize(14)
            f.setBold(True)
            fm = QFontMetrics(f)
            tw, th = fm.horizontalAdvance(self.bubble) + 24, fm.height() + 14
            bx = max(2, min(W - tw - 2, hx - left - tw / 2))
            by = max(2, hy - top - th - 16)
            path = QPainterPath()
            path.addRoundedRect(QRectF(bx, by, tw, th), 12, 12)
            tail = QPainterPath(QPointF(hx - left - 7, by + th - 1))
            tail.lineTo(hx - left, by + th + 10)
            tail.lineTo(hx - left + 7, by + th - 1)
            path = path.united(tail)
            p.setPen(QPen(QColor("#2a1c22"), 2))
            bubble = QColor(self.cfg["bubble_color"])
            p.setBrush(bubble)
            p.drawPath(path)
            p.setFont(f)
            p.setPen(QColor("#2a1c22") if bubble.lightness() > 120 else QColor("#ffffff"))
            p.drawText(QRectF(bx, by, tw, th), Qt.AlignCenter, self.bubble)
        p.end()
        pix, mask = with_mask(img)
        self.fx.present(pix, mask, left, top)
        if not self.fx.isVisible():
            self.fx.show()

    def update_ball(self, dt):
        b = self.ball
        if b is None:
            return
        r = 14 * self.s + 3
        lo, hi = self.span()
        b["vy"] += GRAVITY * 0.7 * dt
        b["x"] += b["vx"] * dt
        b["y"] += b["vy"] * dt
        b["a"] += b["vx"] * dt / r * 57
        if not lo <= b["x"] <= hi:
            b["x"], b["vx"] = self.clamp(b["x"]), -b["vx"] * 0.8
        floor = self.floor(b["x"])
        if b["y"] > floor - r:
            b["y"] = floor - r
            b["vy"] = -b["vy"] * 0.62 if b["vy"] > 90 else 0.0
            b["vx"] *= 1 - 2.2 * dt
        d = int(r * 2 + 4)
        img = blank(d, d)
        p = QPainter(img)
        p.setRenderHint(QPainter.Antialiasing)
        p.translate(d / 2, d / 2)
        p.rotate(b["a"])
        g = QRadialGradient(-r / 3, -r / 3, r * 1.6)
        ball = QColor(self.cfg["ball_color"])
        g.setColorAt(0, ball.lighter(150))
        g.setColorAt(1, ball.darker(120))
        p.setBrush(g)
        p.setPen(QPen(QColor("#3a1608"), 2))
        p.drawEllipse(QPointF(0, 0), r, r)
        p.setPen(QPen(QColor("#fff1dc"), 2))
        p.drawArc(QRectF(-r * 1.6, -r * 0.8, r * 1.6, r * 1.6), -50 * 16, 100 * 16)
        p.drawArc(QRectF(0, -r * 0.8, r * 1.6, r * 1.6), 130 * 16, 100 * 16)
        p.end()
        pix, mask = with_mask(img)
        self.ball_win.present(pix, mask, int(b["x"] - d / 2), int(b["y"] - d / 2))
        if not self.ball_win.isVisible():
            self.ball_win.show()

    # ------------------------------------------------------------ desktop manners
    def stay_on_top(self):
        if self.cfg["hide_fullscreen"]:
            self.check_fullscreen()
        elif self.hidden:
            self.set_hidden(False)
        if not self.hidden and not self.app.activePopupWidget():
            for w in (self.ball_win, self.win, self.fx):
                if w.isVisible():
                    if IS_WINDOWS:          # stay above the taskbar without taking focus
                        ctypes.windll.user32.SetWindowPos(
                            wintypes.HWND(int(w.winId())), wintypes.HWND(-1), 0, 0, 0, 0, 0x13)
                    else:
                        w.raise_()

    def check_fullscreen(self):
        """Is the focused window fullscreen?"""
        if IS_WINDOWS:
            self.set_hidden(windows_fullscreen())
            return

        def xprop(*args):
            try:
                return subprocess.run(("xprop",) + args, capture_output=True, text=True, timeout=0.3).stdout
            except (OSError, subprocess.SubprocessError):
                return ""

        m = re.search(r"# (0x[0-9a-f]+)", xprop("-root", "_NET_ACTIVE_WINDOW"))
        full = bool(m and int(m.group(1), 16)
                    and "_NET_WM_STATE_FULLSCREEN" in xprop("-id", m.group(1), "_NET_WM_STATE"))
        self.set_hidden(full)

    def set_hidden(self, hidden):
        if hidden == self.hidden:
            return
        self.hidden = hidden
        if hidden:
            for w in (self.win, self.fx, self.ball_win):
                w.hide()
        else:
            self.now = time.monotonic()
            self.win.show()

    # ------------------------------------------------------------ menu
    def apply_opacity(self):
        for w in (self.win, self.fx, self.ball_win):
            w.setWindowOpacity(self.cfg["opacity"] / 100)

    def set_option(self, key, value):
        update_config(**{key: value})
        self.reload()

    def reload(self):
        """Pick up settings saved by the settings app or the menu."""
        stamp = config_stamp()
        if stamp == self.stamp:
            return
        self.stamp = stamp
        old, self.cfg = self.cfg, load_config()
        changed = {k for k in self.cfg if self.cfg[k] != old[k]}
        if "shirt" in changed:
            self.art.wear(self.cfg["shirt"])
        if changed & {"shirt", "scale"}:
            self.cache.clear()
        if "opacity" in changed:
            self.apply_opacity()
        if changed & {"reminder_on", "reminder_minutes"}:
            self.next_reminder = self.now + self.cfg["reminder_minutes"] * 60
            self.pending_reminder = False
        if "chatter_minutes" in changed:
            self.next_thought = self.now + self.cfg["chatter_minutes"] * 60
        if "allow_play" in changed and not self.cfg["allow_play"] and self.state == "play":
            self.go("idle", 1)
        if "night_sleep" in changed and not self.cfg["night_sleep"] and self.state == "sleep":
            self.wake()
        if "quiet" in changed:
            self.say("Okay, I'll be quiet." if self.cfg["quiet"] else "Yay, playtime!", 2, important=True)
            self.go("idle", 1.5)
        if self.tray:
            if "pet_name" in changed:
                self.tray.setToolTip(self.cfg["pet_name"])
            self.tray_menu = self.menu()
            self.tray.setContextMenu(self.tray_menu)

    def accept(self):
        sock = self.server.nextPendingConnection()
        sock.readyRead.connect(lambda: self.receive(sock))
        sock.disconnected.connect(sock.deleteLater)

    def receive(self, sock):
        while sock.canReadLine():
            name = bytes(sock.readLine()).decode(errors="ignore").strip()
            if name not in COMMANDS:
                continue
            if name == "quit":
                QTimer.singleShot(0, self.app.quit)
            elif name == "wake":
                if self.state in ("sleep", "liedown", "sit"):
                    self.wake("I'm up!")
            else:
                self.command({"come": self.come_here, "chase": lambda: self.start_chase(by_user=True),
                              "play": self.play, "dance": self.dance, "jump": self.jump,
                              "stretch": self.stretch, "soldier": self.soldier, "remind": self.remind,
                              "sit": lambda: self.sit(60), "sleep": lambda: self.sleep(600)}[name])

    def open_settings(self):
        spawn(pet=False)

    def menu(self):
        m = QMenu()
        m.addAction("Settings...").triggered.connect(self.open_settings)
        m.addSeparator()
        for label, fn in (("Come here", self.come_here),
                          ("Chase my mouse", lambda: self.start_chase(by_user=True)),
                          ("Play ball", self.play), ("Dance", self.dance), ("Jump", self.jump),
                          ("Stretch", self.stretch), ("Play soldier", self.soldier),
                          ("Sit down", lambda: self.sit(60)), ("Go to sleep", lambda: self.sleep(600))):
            m.addAction(label).triggered.connect(lambda _=False, f=fn: self.command(f))
        m.addSeparator()
        for label, key in (("Quiet mode (stay in the corner)", "quiet"), ("Chase mouse on his own", "chase"),
                           ("Speech bubbles", "chatter"), ("Hide during fullscreen", "hide_fullscreen")):
            a = m.addAction(label)
            a.setCheckable(True)
            a.setChecked(bool(self.cfg[key]))
            a.toggled.connect(lambda v, k=key: self.set_option(k, v))
        size = m.addMenu("Size")
        for label, v in (("Tiny", 0.5), ("Small", 0.65), ("Medium", 0.8), ("Large", 1.0), ("Huge", 1.3)):
            a = size.addAction(label)
            a.setCheckable(True)
            a.setChecked(abs(self.s - v) < 0.01)
            a.triggered.connect(lambda _=False, v=v: self.set_option("scale", v))
        floor = m.addMenu("Standing height")
        for label, d in (("Raise", 8), ("Lower", -8), ("Reset", None)):
            floor.addAction(label).triggered.connect(
                lambda _=False, d=d: self.set_option("floor_offset", 0 if d is None else self.cfg["floor_offset"] + d))
        m.addSeparator()
        m.addAction("Say goodbye (quit)").triggered.connect(self.app.quit)
        self._menu = m
        return m

    def popup(self, pos):
        m = self.menu()
        m.popup(pos)
        if IS_WINDOWS:              # otherwise clicking elsewhere would not close it
            m.activateWindow()

    def command(self, fn):
        if self.state not in ("drag", "fall", "air"):
            fn()

    def make_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        head = self.art.img["idle"][0].copy(self.art.ax - 48, self.art.ay - 165, 96, 96)
        self.tray = QSystemTrayIcon(QIcon(QPixmap.fromImage(head)))
        self.tray.setToolTip("Deskboy")
        self.tray.activated.connect(
            lambda reason: reason == QSystemTrayIcon.Trigger and self.popup(QCursor.pos()))
        self.app.aboutToQuit.connect(self.tray.hide)
        self.tray.setToolTip(self.cfg["pet_name"])
        self.tray_menu = self.menu()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.show()


def main():
    signal.signal(signal.SIGINT, signal.SIG_DFL)
    signal.signal(signal.SIGTERM, signal.SIG_DFL)
    if IS_WINDOWS:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
    elif "DISPLAY" not in os.environ:
        raise SystemExit("No X display found. Run this from a desktop session (XWayland is fine).")
    app = QApplication(sys.argv)
    app.setApplicationName("Deskboy")
    app.setQuitOnLastWindowClosed(False)
    lock = QLockFile(f"{QDir.tempPath()}/{SOCKET}.lock")
    if not lock.tryLock(100):
        raise SystemExit("Deskboy is already running.")
    boy = Boy(app)
    hour = time.localtime().tm_hour
    greeting = ("You're up late" if hour >= 22 or hour < 5 else
                "Good morning" if hour < 12 else "Good afternoon" if hour < 17 else "Good evening")
    who = boy.cfg["your_name"]
    greeting += f", {who}!" if who else "!"
    QTimer.singleShot(900, lambda: boy.say(greeting, 3))
    if ON_WAYLAND:
        print("Wayland session: mouse chasing only sees the pointer over XWayland windows. "
              "Log in with an Xorg session for full chasing.")
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
