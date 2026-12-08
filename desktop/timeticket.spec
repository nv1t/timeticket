# PyInstaller spec for the desktop build. Produces a native binary for whichever
# OS you run it on (PyInstaller does not cross-compile). Build with:
#   pyinstaller desktop/timeticket.spec
# Run from the repo root (paths below are relative to it).
import sys
from pathlib import Path

block_cipher = None
repo_root = Path(SPECPATH).parent

if sys.platform == "win32":
    platform_hidden = ["webview.platforms.winforms", "webview.platforms.edgechromium"]
elif sys.platform == "darwin":
    platform_hidden = ["webview.platforms.cocoa"]
else:
    platform_hidden = ["webview.platforms.gtk"]

a = Analysis(
    ["launcher.py"],
    pathex=[str(repo_root)],
    binaries=[],
    datas=[
        (str(repo_root / "app" / "templates"), "app/templates"),
        (str(repo_root / "app" / "static"), "app/static"),
    ],
    hiddenimports=platform_hidden,
    hookspath=[],
    runtime_hooks=[],
    # Not used by the app; pulling it in only risks picking up a mismatched
    # system numpy/matplotlib pair when building from a --system-site-packages venv.
    excludes=["matplotlib"],
    win_no_prefer_redirects=False,
    win_private_assemblies=False,
    cipher=block_cipher,
)

pyz = PYZ(a.pure, a.zipped_data, cipher=block_cipher)

exe = EXE(
    pyz,
    a.scripts,
    a.binaries,
    a.zipfiles,
    a.datas,
    [],
    name="TimeTicket",
    debug=False,
    bootloader_ignore_signals=False,
    strip=False,
    upx=True,
    upx_exclude=[],
    runtime_tmpdir=None,
    console=False,
    disable_windowed_traceback=False,
    argv_emulation=False,
    target_arch=None,
    codesign_identity=None,
    entitlements_file=None,
)
