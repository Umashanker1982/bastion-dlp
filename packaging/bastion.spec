# PyInstaller spec for the downloadable Bastion app. Build with: uv run python scripts/build_app.py
# One folder (not one file): the app starts in seconds instead of unpacking ~400 MB on every launch.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, copy_metadata

ROOT = Path(SPECPATH).parent
sys.path.insert(0, str(ROOT / "src"))
from bastion import __version__  # noqa: E402

datas, binaries, hiddenimports = [], [], []
# The language model and spaCy's registered functions are found through package metadata and
# entry points, so collect them whole.
for pkg in ["en_core_web_md", "spacy", "thinc", "spacy_legacy", "spacy_loggers", "srsly", "catalogue",
            "confection", "blis", "cymem", "preshed", "murmurhash", "wasabi", "langcodes", "weasel"]:
    try:
        d, b, h = collect_all(pkg)
    except Exception:
        continue
    datas += d; binaries += b; hiddenimports += h
for pkg in ["spacy", "thinc", "en_core_web_md", "pywebview", "python-docx", "pypdf", "bastion-dlp"]:
    try:
        datas += copy_metadata(pkg)
    except Exception:
        pass
datas += collect_data_files("bastion", includes=["data/*", "app/web/*"])
datas += collect_data_files("webview")
datas += collect_data_files("docx")
hiddenimports += ["bastion.app.api", "bastion.app.main"]

if sys.platform == "win32":
    from PyInstaller.utils.hooks import collect_dynamic_libs, collect_submodules

    hiddenimports += collect_submodules("winrt")
    binaries += collect_dynamic_libs("winrt")
    hiddenimports += ["winrt.windows.security.credentials.ui", "winrt.windows.foundation",
                      "webview.platforms.edgechromium", "webview.platforms.winforms", "clr"]
elif sys.platform == "darwin":
    hiddenimports += ["webview.platforms.cocoa", "LocalAuthentication"]
else:
    hiddenimports += ["webview.platforms.qt", "qtpy"]

# Never shipped: build-time and research tools, test frameworks, GUI toolkits the app doesn't use.
excludes = ["duckdb", "pyarrow", "openpyxl", "wordfreq", "presidio_analyzer", "pytest", "IPython",
            "matplotlib", "tkinter", "torch", "tensorflow", "PyQt5", "PySide2", "PySide6", "gi",
            # Qt modules the window doesn't use (QML, Qt Quick and their 3D plug-ins are ~300 MB)
            "PyQt6.QtQml", "PyQt6.QtQuick", "PyQt6.QtQuickWidgets", "PyQt6.QtPositioning"]

a = Analysis([str(ROOT / "packaging" / "launcher.py")], pathex=[str(ROOT / "src")], binaries=binaries,
             datas=datas, hiddenimports=hiddenimports, excludes=excludes, noarchive=False)


def _keep(entry):
    """Qt's interface translations are not used (Bastion's own text is English); Chromium needs
    only its en-US resource pack."""
    dest = entry[0].replace("\\", "/")
    if "/Qt6/translations/" in dest:
        return dest.endswith("qtwebengine_locales/en-US.pak")
    return True


a.datas = [d for d in a.datas if _keep(d)]
pyz = PYZ(a.pure)
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="Bastion", console=False,
          icon=str(ROOT / "packaging" / ("bastion.ico" if sys.platform == "win32" else "bastion.icns"))
          if (ROOT / "packaging" / ("bastion.ico" if sys.platform == "win32" else "bastion.icns")).exists() else None)
coll = COLLECT(exe, a.binaries, a.datas, name="Bastion")
if sys.platform == "darwin":
    app = BUNDLE(coll, name="Bastion.app", bundle_identifier="dev.umashanker.bastion",
                 version=__version__, info_plist={"NSHighResolutionCapable": True,
                                                  "LSMinimumSystemVersion": "11.0"})
