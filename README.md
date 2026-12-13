# Deskboy

A little boy who lives on your desktop. He walks, runs, jumps, sits, stretches,
dances, plays ball, chases your mouse and naps on the taskbar. A settings app
controls how he looks and behaves, and he keeps running after you close it.

## Download

| System | File |
|---|---|
| Ubuntu, Debian, Mint, Pop!_OS | [downloads/deskboy_2.1_all.deb](downloads/deskboy_2.1_all.deb) |
| Windows 10 and 11 (64-bit) | [downloads/Deskboy.exe](downloads/Deskboy.exe) |

### Linux

    sudo apt install ./deskboy_2.1_all.deb

Open **Deskboy** from the app menu. Other distributions: clone this repo and run
`./install.sh`. Remove with `sudo apt remove deskboy` or `./uninstall.sh`.

### Windows

Put `Deskboy.exe` somewhere permanent and double-click it. There is nothing to
install, and the first start takes a few seconds. The file is not code-signed, so
Windows may show "Windows protected your PC": choose **More info > Run anyway**.

To remove it: untick "Start him when I log in", click "Send him away", delete the
file, and delete `%APPDATA%\deskboy`. If you move the file, tick the login option
again.

## Playing with him

| You do | He does |
|---|---|
| Click | Says hi, jumps, cheers or dances |
| Double-click | Chases your mouse |
| Drag and let go | Gets carried, then falls |
| Rub the pointer over him | Giggles, hearts |
| Click four times quickly | Runs away |
| Right-click (or tray icon) | Menu with settings, actions and quit |

He never takes keyboard focus, and hides while a window is fullscreen.

## Settings

| Tab | What you can change |
|---|---|
| Look | Name, size, opacity, shirt colour, bubble and ball colours |
| Behaviour | Energy, speed, jump height, which things he does on his own |
| Talking | Your name, his lines, how often he talks, reminders |
| Desktop | Start at login, quiet mode, where he wanders, standing height, night sleep |

## Known limits

- Linux: full behaviour needs an X11 (Xorg) session. On Wayland he runs through
  XWayland: mouse chasing and fullscreen hiding work only partly.
- Testing so far: a virtual X11 desktop for Linux, and Wine (a Windows emulator)
  for the `.exe`. It has not yet been tried on a real Windows PC.

## Code

| File | Purpose |
|---|---|
| `deskboy.py` | The pet: windows, animation, behaviour |
| `studio.py` | The settings app |
| `core.py` | Settings and platform differences shared by both |
| `app.py` | Entry point of the Windows `.exe` |
| `frames/` | Animation frames cut from `assets/spritesheet.png` |
| `build_frames.py` | Rebuilds `frames/` (needs Pillow, numpy, scipy) |

Run from source (Python 3 with PyQt5): `python3 studio.py`

### Building

Linux package (writes the `.deb` to the parent folder):

    ./build_deb.sh

Windows program, run on Windows (writes `dist\Deskboy.exe`):

    pip install PyQt5 pyinstaller
    pyinstaller Deskboy.spec
