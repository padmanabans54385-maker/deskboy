#!/usr/bin/env python3
"""Deskboy settings. Closing this window leaves him running on the desktop."""
import os
import sys

if "DISPLAY" in os.environ and sys.platform != "win32":
    os.environ["QT_QPA_PLATFORM"] = "xcb"

from PyQt5.QtCore import Qt, QTimer
from PyQt5.QtGui import QColor, QIcon, QImage, QPainter, QPixmap
from PyQt5.QtNetwork import QLocalServer, QLocalSocket
from PyQt5.QtWidgets import (QApplication, QButtonGroup, QCheckBox, QColorDialog, QFormLayout,
                             QGridLayout, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
                             QPlainTextEdit, QPushButton, QSlider, QSpinBox, QTabWidget,
                             QVBoxLayout, QWidget)

import core

SHIRTS = (("", "#e8668c", "Pink"), ("#4f8fe8", "#4f8fe8", "Blue"), ("#3fbf7f", "#3fbf7f", "Green"),
          ("#e8b33f", "#e8b33f", "Yellow"), ("#9a6be8", "#9a6be8", "Purple"),
          ("#e8503f", "#e8503f", "Red"), ("#f4f4f4", "#f4f4f4", "White"))

STYLE = """
QWidget { font-size: 13px; }
QLabel#title { font-size: 22px; font-weight: bold; }
QLabel#hint { color: gray; }
QPushButton { padding: 6px 12px; }
QPushButton#power { font-weight: bold; padding: 8px 18px; }
"""


def send(command):
    """Send a command to the pet. False if he is not running."""
    sock = QLocalSocket()
    sock.connectToServer(core.SOCKET)
    if not sock.waitForConnected(150):
        return False
    if command:
        sock.write((command + "\n").encode())
        sock.waitForBytesWritten(300)
    sock.disconnectFromServer()
    return True


def start_pet():
    """Start him as a separate program so he outlives this window."""
    core.spawn(pet=True)


class Studio(QWidget):
    def __init__(self):
        super().__init__()
        self.cfg = core.load_config()
        self.stamp = core.config_stamp()
        self.loaders = []                       # functions that put cfg back into the controls
        self.loading = False
        self.frame = 0
        self.setWindowIcon(QIcon(str(core.HERE / "icon.png")))
        self.setMinimumWidth(560)

        page = QVBoxLayout(self)
        top = QHBoxLayout()
        self.preview = QLabel()
        self.preview.setFixedSize(170, 170)
        self.preview.setAlignment(Qt.AlignCenter)
        top.addWidget(self.preview)
        head = QVBoxLayout()
        self.title = QLabel(objectName="title")
        self.status = QLabel()
        self.power = QPushButton(objectName="power")
        self.power.clicked.connect(self.toggle_power)
        for w in (self.title, self.status, self.power):
            head.addWidget(w, alignment=Qt.AlignLeft)
        head.addStretch()
        top.addLayout(head, 1)
        page.addLayout(top)

        actions = QGridLayout()
        self.buttons = []
        for i, (label, cmd) in enumerate((("Come here", "come"), ("Chase mouse", "chase"),
                                          ("Play ball", "play"), ("Dance", "dance"), ("Jump", "jump"),
                                          ("Stretch", "stretch"), ("Sit", "sit"), ("Sleep", "sleep"),
                                          ("Wake up", "wake"), ("Soldier", "soldier"))):
            b = QPushButton(label)
            b.clicked.connect(lambda _=False, c=cmd: send(c))
            actions.addWidget(b, i // 5, i % 5)
            self.buttons.append(b)
        page.addLayout(actions)

        tabs = QTabWidget()
        tabs.addTab(self.look_tab(), "Look")
        tabs.addTab(self.behaviour_tab(), "Behaviour")
        tabs.addTab(self.talk_tab(), "Talking")
        tabs.addTab(self.desktop_tab(), "Desktop")
        page.addWidget(tabs)

        foot = QHBoxLayout()
        note = QLabel("Changes apply at once. You can close this window; he stays on your desktop.",
                      objectName="hint")
        note.setWordWrap(True)
        foot.addWidget(note, 1)
        reset = QPushButton("Reset to defaults")
        reset.clicked.connect(self.reset)
        foot.addWidget(reset)
        page.addLayout(foot)

        self.load()
        self.animate_timer = QTimer(self, timeout=self.animate)
        self.animate_timer.start(90)
        self.poll_timer = QTimer(self, timeout=self.poll)
        self.poll_timer.start(700)
        self.starting = 0
        if not send(""):
            self.toggle_power()
        self.poll()

    # ---------------------------------------------------------------- controls
    def save(self, key, value):
        if not self.loading:
            self.cfg = core.update_config(**{key: value})
            self.stamp = core.config_stamp()
            if key in ("shirt", "pet_name"):
                self.refresh_header()

    def load(self):
        self.loading = True
        for fn in self.loaders:
            fn()
        self.loading = False
        self.refresh_header()

    def slider(self, key, lo, hi, factor=1, suffix="%"):
        box = QWidget()
        row = QHBoxLayout(box)
        row.setContentsMargins(0, 0, 0, 0)
        s = QSlider(Qt.Horizontal)
        s.setRange(lo, hi)
        value = QLabel()
        value.setMinimumWidth(48)
        row.addWidget(s, 1)
        row.addWidget(value)

        def changed(v):
            value.setText(f"{v}{suffix}")
            self.save(key, v / factor if factor != 1 else v)
        s.valueChanged.connect(changed)

        def fill():
            s.setValue(round(self.cfg[key] * factor))
            value.setText(f"{s.value()}{suffix}")
        self.loaders.append(fill)
        return box

    def check(self, key, label):
        c = QCheckBox(label)
        c.toggled.connect(lambda v: self.save(key, v))
        self.loaders.append(lambda: c.setChecked(self.cfg[key]))
        return c

    def spin(self, key, lo, hi, suffix):
        s = QSpinBox()
        s.setRange(lo, hi)
        s.setSuffix(suffix)
        s.setKeyboardTracking(False)
        s.valueChanged.connect(lambda v: self.save(key, v))
        self.loaders.append(lambda: s.setValue(self.cfg[key]))
        return s

    def line(self, key, placeholder=""):
        e = QLineEdit()
        e.setMaxLength(60)
        e.setPlaceholderText(placeholder)
        e.textEdited.connect(lambda t: self.save(key, t))
        self.loaders.append(lambda: e.setText(self.cfg[key]))
        return e

    def color_button(self, key, title):
        b = QPushButton("Choose...")

        def paint():
            icon = QPixmap(16, 16)
            icon.fill(QColor(self.cfg[key]))
            b.setIcon(QIcon(icon))

        def pick():
            c = QColorDialog.getColor(QColor(self.cfg[key]), self, title)
            if c.isValid():
                self.save(key, c.name())
                paint()
        b.clicked.connect(pick)
        self.loaders.append(paint)
        return b

    # ---------------------------------------------------------------- tabs
    def look_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.addRow("His name", self.line("pet_name", "Deskboy"))
        form.addRow("Size", self.slider("scale", 40, 160, factor=100))
        form.addRow("Opacity", self.slider("opacity", 30, 100))

        shirts = QWidget()
        row = QHBoxLayout(shirts)
        row.setContentsMargins(0, 0, 0, 0)
        group = QButtonGroup(shirts)
        swatches = {}
        for value, shown, name in SHIRTS:
            b = QPushButton()
            b.setCheckable(True)
            b.setFixedSize(30, 30)
            b.setToolTip(name)
            b.setAccessibleName(f"{name} shirt")
            b.setStyleSheet(f"QPushButton {{ background: {shown}; border: 1px solid #777; border-radius: 15px; padding: 0; }}"
                            "QPushButton:checked { border: 3px solid palette(text); }")
            b.clicked.connect(lambda _=False, v=value: self.save("shirt", v))
            group.addButton(b)
            swatches[value] = b
            row.addWidget(b)
        other = QPushButton("Other...")

        def pick():
            c = QColorDialog.getColor(QColor(self.cfg["shirt"] or "#e8668c"), self, "Shirt colour")
            if c.isValid():
                self.save("shirt", c.name())
                self.load()
        other.clicked.connect(pick)
        row.addWidget(other)
        row.addStretch()

        def fill():
            group.setExclusive(False)
            for value, b in swatches.items():
                b.setChecked(value == self.cfg["shirt"])
            group.setExclusive(True)
        self.loaders.append(fill)
        form.addRow("Shirt", shirts)
        form.addRow("Speech bubble colour", self.color_button("bubble_color", "Speech bubble colour"))
        form.addRow("Ball colour", self.color_button("ball_color", "Ball colour"))
        return tab

    def behaviour_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.addRow("Energy (calm to lively)", self.slider("activity", 0, 100))
        form.addRow("Walking and running speed", self.slider("speed", 40, 200))
        form.addRow("Jump height", self.slider("jump_power", 40, 200))
        box = QWidget()
        grid = QGridLayout(box)
        grid.setContentsMargins(0, 0, 0, 0)
        for i, (key, label) in enumerate(core.ACTIVITIES):
            grid.addWidget(self.check(f"allow_{key}", label), i // 3, i % 3)
        form.addRow("On his own he may", box)
        form.addRow("", self.check("chase", "Chase the mouse now and then"))
        return tab

    def talk_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        form.addRow("Your name", self.line("your_name", "So he can greet you"))
        form.addRow("", self.check("chatter", "Show speech bubbles"))
        form.addRow("Says something every", self.spin("chatter_minutes", 1, 60, " min"))
        text = QPlainTextEdit()
        text.setFixedHeight(90)
        text.textChanged.connect(lambda: self.save(
            "phrases", [t for t in text.toPlainText().split("\n")]))
        self.loaders.append(lambda: text.setPlainText("\n".join(self.cfg["phrases"])))
        form.addRow("His lines, one per line\n({name} = your name)", text)
        form.addRow("", self.check("reminder_on", "Remind me"))
        form.addRow("Reminder message", self.line("reminder_text", "Drink some water!"))
        form.addRow("Remind every", self.spin("reminder_minutes", 1, 240, " min"))
        test = QPushButton("Try the reminder")
        test.clicked.connect(lambda: send("remind"))
        self.buttons.append(test)
        form.addRow("", test)
        return tab

    def desktop_tab(self):
        tab = QWidget()
        form = QFormLayout(tab)
        login = QCheckBox("Start him when I log in")
        login.toggled.connect(lambda v: None if self.loading else core.set_autostart(v))
        self.loaders.append(lambda: login.setChecked(core.autostart_enabled()))
        form.addRow("", login)
        form.addRow("", self.check("quiet", "Quiet mode (sits in the corner)"))
        form.addRow("", self.check("hide_fullscreen", "Hide while something is fullscreen"))
        form.addRow("Wanders from", self.slider("roam_left", 0, 90))
        form.addRow("Wanders to", self.slider("roam_right", 10, 100))
        form.addRow("Standing height", self.spin("floor_offset", -300, 600, " px"))
        form.addRow("", self.check("night_sleep", "Sleep at night"))
        hours = QWidget()
        row = QHBoxLayout(hours)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.spin("night_start", 0, 23, ":00"))
        row.addWidget(QLabel("to"))
        row.addWidget(self.spin("night_end", 0, 23, ":00"))
        row.addStretch()
        form.addRow("Night is", hours)
        if os.environ.get("XDG_SESSION_TYPE") == "wayland":
            warn = QLabel("You are on Wayland: mouse chasing and fullscreen hiding work only partly. "
                          "An Xorg session gives the full behaviour.", objectName="hint")
            warn.setWordWrap(True)
            form.addRow(warn)
        return tab

    # ---------------------------------------------------------------- live parts
    def refresh_header(self):
        name = self.cfg["pet_name"] or "Deskboy"
        self.title.setText(name)
        self.setWindowTitle(f"{name} - settings")
        self.idle = []
        for anim, i in [("idle", 0)] * 20 + [("dance", n) for n in (0, 1, 2, 3, 4, 3, 2, 1)] * 2:
            img = QImage(str(core.HERE / f"frames/{anim}_{i}.png"))
            img = core.tint_shirt(img, core.HERE / f"frames/shirt/{anim}_{i}.png", self.cfg["shirt"])
            self.idle.append(QPixmap.fromImage(img.copy(35, 16, 170, 184)).scaled(
                170, 170, Qt.KeepAspectRatio, Qt.SmoothTransformation))

    def animate(self):
        if self.isVisible() and not self.isMinimized():
            self.frame = (self.frame + 1) % len(self.idle)
            self.preview.setPixmap(self.idle[self.frame])

    def poll(self):
        running = send("")
        self.starting = 0 if running else max(0, self.starting - 1)
        self.status.setText("Running on your desktop" if running else
                            "Starting..." if self.starting else "Not running")
        self.power.setText("Send him away" if running else "Bring him out")
        self.running = running
        for b in self.buttons:
            b.setEnabled(running)
        stamp = core.config_stamp()
        if stamp != self.stamp:                 # changed from his right-click menu
            self.stamp, self.cfg = stamp, core.load_config()
            self.load()

    def toggle_power(self):
        if send(""):
            send("quit")
        else:
            start_pet()
            self.starting = 30             # the .exe unpacks itself first
        QTimer.singleShot(400, self.poll)

    def reset(self):
        if QMessageBox.question(self, "Reset to defaults",
                                "Put every setting back to how it started?") == QMessageBox.Yes:
            self.cfg = core.update_config(**core.DEFAULTS)
            self.stamp = core.config_stamp()
            self.load()


def main():
    if core.IS_WINDOWS:
        QApplication.setAttribute(Qt.AA_EnableHighDpiScaling)
        QApplication.setAttribute(Qt.AA_UseHighDpiPixmaps)
    app = QApplication(sys.argv)
    app.setApplicationName("Deskboy")
    app.setDesktopFileName("deskboy")
    app.setStyle("Fusion")
    app.setStyleSheet(STYLE)
    name = core.SOCKET + "-settings"
    other = QLocalSocket()
    other.connectToServer(name)
    if other.waitForConnected(150):         # already open: it raises itself
        return
    QLocalServer.removeServer(name)
    server = QLocalServer()
    server.setSocketOptions(QLocalServer.UserAccessOption)
    server.listen(name)
    window = Studio()
    window.show()

    def surface():
        server.nextPendingConnection().close()
        window.showNormal()
        window.raise_()
        window.activateWindow()
    server.newConnection.connect(surface)
    sys.exit(app.exec_())


if __name__ == "__main__":
    main()
