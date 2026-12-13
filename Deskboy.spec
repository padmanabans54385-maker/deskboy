# Windows build of Deskboy (run with PyInstaller on Windows)
import re
a = Analysis(['app.py'], datas=[('frames', 'frames'), ('icon.png', '.')],
             excludes=['ssl', '_ssl', '_hashlib', 'lzma', '_lzma', 'bz2', '_bz2', 'decimal', '_decimal',
                       'sqlite3', 'tkinter', 'unittest', 'pydoc_data'])
# parts of Qt that a painted 2D pet never loads
unused = re.compile(r'(opengl32sw|d3dcompiler|libglesv2|libegl|qt5quick|qt5qml|qt5dbus|qt5svg|qt5websockets'
                    r'|libcrypto|libssl|[\\/]translations[\\/]|qwebgl|qoffscreen|qminimal|[\\/]imageformats[\\/]q(?!ico)'
                    r'|platformthemes|iconengines|generic[\\/])', re.I)
a.binaries = [x for x in a.binaries if not unused.search(x[0])]
a.datas = [x for x in a.datas if not unused.search(x[0])]
exe = EXE(PYZ(a.pure), a.scripts, a.binaries, a.datas, [], name='Deskboy', console=False,
          icon='deskboy.ico', upx=False)
