# PyInstaller specification. Build from the repository root:
#   python packaging/make_icon.py build/icon
#   pyinstaller --noconfirm packaging/msparser.spec
# Result: dist/MSparser/ (Windows, Linux: executable + libraries) and, on macOS,
# dist/MSparser.app. An executable only runs on the operating system it was built on.
import sys
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_submodules, copy_metadata

root = Path(SPECPATH).parent
icons = root / "build" / "icon"
datas = [(str(root / "msparser" / "app.py"), "msparser")]
binaries, hidden = [], collect_submodules("msparser")
packages = ["streamlit", "altair", "pyarrow", "ruptures", "molmass", "pyteomics", "psims", "statsmodels", "patsy",
            "rdkit"]
try:  # application window (Edge WebView2 on Windows, WebKit on macOS); optional
    import webview  # noqa: F401

    packages.append("webview")
except ImportError:
    print("pywebview not installed: the application will open in the web browser")
for pkg in packages:
    d, b, h = collect_all(pkg)
    datas += d
    binaries += b
    hidden += h
for pkg in ("streamlit", "altair", "pandas", "numpy", "pyarrow"):
    datas += copy_metadata(pkg)

if sys.platform == "win32":
    icon = icons / "msparser.ico"
elif sys.platform == "darwin":
    icon = icons / "msparser.icns" if (icons / "msparser.icns").exists() else icons / "msparser.png"
else:
    icon = None
icon = str(icon) if icon and Path(icon).exists() else None

a = Analysis(
    [str(root / "packaging" / "run_app.py")],
    pathex=[str(root)], binaries=binaries, datas=datas, hiddenimports=hidden,
    excludes=["pytest", "IPython", "notebook"],
)
pyz = PYZ(a.pure)
# No console window on Windows and macOS: the program opens its own window; its
# output goes to <home>/.msparser/msparser.log.
exe = EXE(pyz, a.scripts, [], exclude_binaries=True, name="MSparser",
          console=sys.platform.startswith("linux"), icon=icon)
coll = COLLECT(exe, a.binaries, a.datas, name="MSparser")
if sys.platform == "darwin":
    app = BUNDLE(
        coll, name="MSparser.app", icon=icon, bundle_identifier="io.github.qdher.msparser",
        info_plist={"CFBundleDisplayName": "MSparser", "NSHighResolutionCapable": True,
                    "LSMinimumSystemVersion": "11.0"},
    )
