"""Entry point of the packaged application.

MSparser [folder [intensity|stability]]
    Starts the interface server on this computer (localhost, a free port) in a
    child process and shows it in an application window. Closing the window
    stops the program. Without a window toolkit, the default web browser is
    used and a small window (or the terminal) offers "Quit".

MSparser --serve PORT [folder [mode]]
    Internal: runs the interface server (started by the line above).

Environment (for tests and troubleshooting):
    MSPARSER_UI=window|browser|none   force how the interface is shown
                                      (none: print the address and wait)
    MSPARSER_SMOKE_TEST=<file>        start the server, check that it answers,
                                      write the result as JSON to <file>, quit
The output of the server goes to <home>/.msparser/msparser.log.
"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

APP_NAME = "MSparser"
FROZEN = getattr(sys, "frozen", False)


def _home() -> Path:
    d = Path(os.environ.get("MSPARSER_HOME") or Path.home() / ".msparser")
    d.mkdir(parents=True, exist_ok=True)
    return d


def _log_path() -> Path:
    return _home() / "msparser.log"


def _ensure_streams() -> None:
    """A windowed application has no console: send output to the log file."""
    if sys.stdout is None or sys.stderr is None:
        f = open(_log_path(), "a", buffering=1, encoding="utf-8", errors="replace")
        sys.stdout = sys.stdout or f
        sys.stderr = sys.stderr or f


def _app_file() -> Path:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    return base / "msparser" / "app.py"


# ------------------------------------------------------------------ server
def _watch_parent(pid: int) -> None:
    """Stop the server when the window process ends, even if it crashed."""
    if os.name == "nt":
        import ctypes

        synchronize, infinite = 0x00100000, 0xFFFFFFFF
        handle = ctypes.windll.kernel32.OpenProcess(synchronize, False, pid)
        if handle:
            ctypes.windll.kernel32.WaitForSingleObject(handle, infinite)
        os._exit(0)
    while True:
        if os.getppid() != pid:
            os._exit(0)
        time.sleep(1)


def serve(port: int, extra: list[str]) -> None:
    _ensure_streams()
    parent = os.environ.get("MSPARSER_PARENT_PID")
    if parent:
        threading.Thread(target=_watch_parent, args=(int(parent),), daemon=True).start()
    from streamlit.web import cli as stcli

    sys.argv = [
        "streamlit", "run", str(_app_file()),
        "--global.developmentMode=false",
        "--server.headless=true",            # no browser opened by Streamlit, no e-mail question
        "--server.address=localhost",        # reachable from this computer only
        f"--server.port={port}",
        "--browser.gatherUsageStats=false",  # no usage statistics sent to Streamlit
        "--server.fileWatcherType=none",
        "--client.toolbarMode=minimal",      # no "Deploy" button or developer menu
        "--", *extra,
    ]
    sys.exit(stcli.main())


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def start_server(extra: list[str]) -> tuple[subprocess.Popen, str]:
    port = _free_port()
    if FROZEN:
        cmd = [sys.executable, "--serve", str(port), *extra]
    else:
        cmd = [sys.executable, str(Path(__file__).resolve()), "--serve", str(port), *extra]
    env = dict(os.environ, MSPARSER_PARENT_PID=str(os.getpid()))
    log = open(_log_path(), "w", encoding="utf-8", errors="replace")
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
    proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                            env=env, creationflags=flags)
    return proc, f"http://localhost:{port}"


def wait_ready(proc: subprocess.Popen, url: str, timeout: float = 180.0) -> bool:
    end = time.time() + timeout
    while time.time() < end:
        if proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(f"{url}/_stcore/health", timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(0.3)
    return False


def stop_server(proc: subprocess.Popen) -> None:
    if proc.poll() is None:
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


# ------------------------------------------------------------- front ends
LOADING = """<html><body style="font-family:sans-serif;display:flex;align-items:center;
justify-content:center;height:95vh;color:#52514e;background:#fcfcfb">
<div style="text-align:center"><h2>MSparser</h2><p id="m">Starting, please wait...</p></div>
</body></html>"""


def show_window(proc: subprocess.Popen, url: str) -> None:
    """Native application window (Edge WebView2 on Windows, WebKit on macOS)."""
    import webview

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
    except (AttributeError, TypeError):
        pass
    window = webview.create_window(APP_NAME, html=LOADING, width=1400, height=900, min_size=(900, 600))

    def load():
        if wait_ready(proc, url):
            window.load_url(url)
        else:
            window.load_html(LOADING.replace("Starting, please wait...",
                                             f"The program could not start. See the log file: {_log_path()}"))

    webview.start(load)  # returns when the window is closed


def show_browser(proc: subprocess.Popen, url: str) -> None:
    """Default web browser, with a small window to reopen it or quit."""
    import webbrowser

    ready = wait_ready(proc, url)
    if ready:
        webbrowser.open(url)
    try:
        import tkinter as tk
    except ImportError:
        print(f"{APP_NAME} is running at {url}" if ready else f"{APP_NAME} could not start; see {_log_path()}")
        print("Close this window or press Ctrl+C to stop it.")
        try:
            proc.wait()
        except KeyboardInterrupt:
            pass
        return
    root = tk.Tk()
    root.title(APP_NAME)
    text = f"{APP_NAME} is running in your web browser.\n{url}" if ready else \
        f"{APP_NAME} could not start.\nSee the log file:\n{_log_path()}"
    tk.Label(root, text=text, padx=24, pady=16, justify="center").pack()
    row = tk.Frame(root, pady=8)
    row.pack()
    if ready:
        tk.Button(row, text="Open in browser", command=lambda: webbrowser.open(url)).pack(side="left", padx=6)
    tk.Button(row, text="Quit", command=root.destroy).pack(side="left", padx=6)
    root.protocol("WM_DELETE_WINDOW", root.destroy)
    root.mainloop()


def smoke_test(proc: subprocess.Popen, url: str, out: str) -> int:
    result = {"server_ready": False, "page_status": None, "webview_import": None, "frozen": FROZEN,
              "platform": sys.platform}
    try:
        import webview  # noqa: F401

        result["webview_import"] = "ok"
    except Exception as e:  # report, do not fail: the browser front end still works
        result["webview_import"] = f"{type(e).__name__}: {e}"
    result["server_ready"] = wait_ready(proc, url)
    if result["server_ready"]:
        try:
            with urllib.request.urlopen(url, timeout=10) as r:
                result["page_status"] = r.status
        except OSError as e:
            result["page_status"] = str(e)
    Path(out).write_text(json.dumps(result, indent=2))
    return 0 if result["server_ready"] and result["page_status"] == 200 else 1


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--serve":
        serve(int(sys.argv[2]), sys.argv[3:5])
        return
    _ensure_streams()
    extra = sys.argv[1:3]  # optional: a folder to open, and the mode
    proc, url = start_server(extra)
    try:
        smoke = os.environ.get("MSPARSER_SMOKE_TEST")
        if smoke:
            sys.exit(smoke_test(proc, url, smoke))
        mode = os.environ.get("MSPARSER_UI", "window")
        if mode == "window":
            try:
                show_window(proc, url)
                return
            except Exception as e:  # no window toolkit (e.g. WebView2 missing): use the browser
                print(f"application window not available ({type(e).__name__}: {e}); using the browser")
        if mode == "none":
            ready = wait_ready(proc, url)
            print(f"{APP_NAME} running at {url}" if ready else f"{APP_NAME} could not start; see {_log_path()}",
                  flush=True)
            proc.wait()
            return
        show_browser(proc, url)
    finally:
        stop_server(proc)


if __name__ == "__main__":
    main()
