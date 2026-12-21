# PyInstaller build recipe for Mini Verse Real TV Flasher (Windows, Linux and macOS).
#   pyinstaller --noconfirm --clean miniverse.spec
# Result: dist/Mini Verse Real TV Flasher/  (keep the whole folder together)
#         on macOS also dist/Mini Verse Real TV Flasher.app (built for the Mac it's built on: Apple Silicon or Intel)
import sys
from PyInstaller.utils.hooks import collect_all

APP = "Mini Verse Real TV Flasher"
datas = [("web", "web"), ("data", "data"), ("core/tapefw.py", "core")]
binaries, hidden = [], ["serial.tools.list_ports"]

for pkg in ("imageio_ffmpeg", "webview"):
    d, b, h = collect_all(pkg)
    datas += d; binaries += b; hidden += h

if sys.platform.startswith("linux"):
    # pywebview's Qt backend (PyQt6 + QtWebEngine); PyInstaller's own hooks pull in the Qt libraries
    hidden += ["qtpy", "PyQt6.QtWebEngineWidgets", "PyQt6.QtWebEngineCore", "PyQt6.QtWebChannel"]

a = Analysis(["app.py"], pathex=["."], binaries=binaries, datas=datas, hiddenimports=hidden,
             excludes=["tkinter.test"], noarchive=False)
if sys.platform.startswith("linux"):
    # Drop Qt parts the app never uses (3D, extra control styles, multimedia, PDF, QML modules, UI
    # translations). The web engine itself needs Core/Gui/Network/Positioning/Qml*/Quick/QuickWidgets/
    # WebChannel/Widgets/OpenGL/PrintSupport, which are all kept. Chromium only needs its en-US locale.
    import re
    DROP = re.compile(r"(Quick3D|QuickControls2|QuickDialogs2|QuickTemplates2|QuickEffects|QuickParticles|QuickShapes|"
                      r"QuickTimeline|QuickVectorImage|Multimedia|SpatialAudio|ShaderTools|Pdf|Charts|DataVisualization|"
                      r"Graphs|Sensors|Bluetooth|Nfc|SerialBus|SerialPort|Test|Designer|Help|Sql|3D|TextToSpeech|"
                      r"RemoteObjects|Scxml|StateMachine|VirtualKeyboard|Lottie|Location|WebSockets|WebView|LabsAnimation)")
    def keep(entry):
        dest = entry[0].replace("\\", "/")
        if "PyQt6/Qt6/qml/" in dest:
            return False
        if "PyQt6/Qt6/translations/" in dest:
            return dest.endswith("qtwebengine_locales/en-US.pak")
        if "PyQt6/" in dest and DROP.search(dest.rsplit("/", 1)[-1]):
            return False
        return True
    a.binaries = [b for b in a.binaries if keep(b)]
    a.datas = [d for d in a.datas if keep(d)]

pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name=APP, console=False,
          icon="web/icon.ico" if sys.platform == "win32" else "web/icon.icns" if sys.platform == "darwin" else None)
coll = COLLECT(exe, a.binaries, a.datas, name=APP)

if sys.platform == "darwin":
    import re as _re
    _v = _re.search(r'APP_VERSION = "([^"]+)"', open("app.py", encoding="utf-8").read()).group(1)
    app = BUNDLE(coll, name=APP + ".app", icon="web/icon.icns", bundle_identifier="io.github.section9agent.miniverse-rtv-flasher",
                 version=_v,
                 info_plist={"CFBundleShortVersionString": _v, "CFBundleVersion": _v, "NSHighResolutionCapable": True,
                             "LSMinimumSystemVersion": "11.0", "CFBundleDisplayName": APP})
