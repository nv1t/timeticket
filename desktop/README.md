# Desktop build (Windows & Linux)

Packages TimeTicket as a single native binary: it runs the Flask app in-process
(via [waitress](https://github.com/Pylons/waitress)) and shows it in a native window
using [pywebview](https://pywebview.flowrl.com/) — Edge WebView2 on Windows (already
present on Windows 10 2004+/11), GTK + WebKit2GTK on Linux. No Docker, no browser
tab, no terminal.

Data (SQLite DB + secret key) is stored per-user, so no admin/root is needed and
the app is single-user with no login by default:

| OS      | Data directory                          |
|---------|------------------------------------------|
| Windows | `%LOCALAPPDATA%\TimeTicket`               |
| Linux   | `$XDG_DATA_HOME/TimeTicket` (usually `~/.local/share/TimeTicket`) |
| macOS   | `~/Library/Application Support/TimeTicket` |

## Build

PyInstaller doesn't cross-compile — build on the OS you're targeting.

### Option A: GitHub Actions (no local Windows/Linux machine needed)

Push a tag matching `desktop-v*`, or run the **Build desktop app** workflow
manually from the Actions tab. It builds on both `windows-latest` and
`ubuntu-latest` runners and uploads `TimeTicket-windows` (`TimeTicket.exe`) and
`TimeTicket-linux` (`TimeTicket`) as workflow artifacts — download from the run page.

### Option B: locally

Linux (needs GTK/WebKit dev headers to build `PyGObject`):

```bash
sudo apt install libgtk-3-dev libwebkit2gtk-4.1-dev gir1.2-webkit2-4.1
python3 -m venv .venv --system-site-packages   # picks up system PyGObject
.venv/bin/pip install -r desktop/requirements.txt
.venv/bin/pyinstaller desktop/timeticket.spec
```

`--system-site-packages` is the simplest way to get a working `gi`/GTK stack in
the venv; building `PyGObject` from a fully isolated venv also works but needs
the same dev headers plus a C compiler.

Windows:

```powershell
py -m venv .venv
.venv\Scripts\activate
pip install -r desktop\requirements.txt
pyinstaller desktop\timeticket.spec
```

Either way, the result is `dist/TimeTicket` (Linux) or `dist\TimeTicket.exe`
(Windows) — one file to share, everything else (templates, static assets, Python
runtime) is bundled inside it.

## Notes

- First launch creates the data directory above with `data.db` and a random
  `secret_key` file; both persist across runs and reinstalls of the binary.
- To reset the app, delete that directory.
- Closing the window exits the process (the background server thread is a daemon).
- On Linux, the built binary needs `libwebkit2gtk` present on the *target*
  machine too (it's a system library, not bundled) — it's preinstalled on most
  desktop distros; otherwise `apt install libwebkit2gtk-4.1-0`.
