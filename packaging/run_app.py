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
        from ctypes import wintypes

        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        k32.OpenProcess.restype = wintypes.HANDLE
        k32.WaitForSingleObject.argtypes = [wintypes.HANDLE, wintypes.DWORD]
        k32.WaitForSingleObject.restype = wintypes.DWORD
        synchronize, infinite, wait_object_0 = 0x00100000, 0xFFFFFFFF, 0
        handle = k32.OpenProcess(synchronize, False, pid)
        if not handle:
            return  # cannot watch: the window process stops the server itself
        if k32.WaitForSingleObject(handle, infinite) == wait_object_0:
            os._exit(0)
        return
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


# The readiness check must not go through a proxy set for the computer
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


class Server:
    """The interface server in a child process, on a free local port."""

    def __init__(self, extra: list[str]):
        self.extra = extra
        self.proc: subprocess.Popen | None = None
        self.url = ""
        self._start()

    def _start(self) -> None:
        port = _free_port()
        if FROZEN:
            cmd = [sys.executable, "--serve", str(port), *self.extra]
        else:
            cmd = [sys.executable, str(Path(__file__).resolve()), "--serve", str(port), *self.extra]
        env = dict(os.environ, MSPARSER_PARENT_PID=str(os.getpid()))
        log = open(_log_path(), "w", encoding="utf-8", errors="replace")
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        self.proc = subprocess.Popen(cmd, stdout=log, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                     env=env, creationflags=flags)
        self.url = f"http://localhost:{port}"

    def ready(self, timeout: float = 180.0, retries: int = 2) -> bool:
        """Wait until the server answers. If it stopped early (for example
        because another program took the port), start it again on a new port."""
        end = time.time() + timeout
        while time.time() < end:
            if self.proc.poll() is not None:
                if retries <= 0:
                    return False
                retries -= 1
                self._start()
                continue
            try:
                with _LOCAL.open(f"{self.url}/_stcore/health", timeout=2) as r:
                    if r.status == 200:
                        return True
            except OSError:
                pass
            time.sleep(0.3)
        return False

    def stop(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.proc.kill()


# ------------------------------------------------------------- front ends
LOADING = """<html><body style="font-family:sans-serif;display:flex;align-items:center;
justify-content:center;height:95vh;color:#52514e;background:#fcfcfb">
<div style="text-align:center"><h2>MSparser</h2><p id="m">Starting, please wait...</p></div>
</body></html>"""


def show_window(server: Server) -> None:
    """Native application window (Edge WebView2 on Windows, WebKit on macOS)."""
    import webview

    if sys.platform == "win32":
        # Without the WebView2 runtime, pywebview silently uses Internet
        # Explorer's engine, which cannot show the interface: use the browser.
        import webview.platforms.winforms as winforms

        if getattr(winforms, "renderer", "edgechromium") != "edgechromium":
            raise RuntimeError("Microsoft Edge WebView2 runtime not found")

    try:
        webview.settings["ALLOW_DOWNLOADS"] = True
    except (AttributeError, TypeError):
        pass
    window = webview.create_window(APP_NAME, html=LOADING, width=1400, height=900, min_size=(900, 600))

    def load():
        if server.ready():
            window.load_url(server.url)
        else:
            window.load_html(LOADING.replace("Starting, please wait...",
                                             f"The program could not start. See the log file: {_log_path()}"))

    webview.start(load)  # returns when the window is closed


def show_browser(server: Server) -> None:
    """Default web browser, with a small window to reopen it or quit."""
    import webbrowser

    ready = server.ready()
    url = server.url
    if ready:
        webbrowser.open(url)
    try:
        import tkinter as tk
    except ImportError:
        print(f"{APP_NAME} is running at {url}" if ready else f"{APP_NAME} could not start; see {_log_path()}")
        print("Close this window or press Ctrl+C to stop it.")
        try:
            server.proc.wait()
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


def smoke_test(server: Server, out: str) -> int:
    """Checks used by the build: the interface file is packaged, the window
    library and its platform part load, the server answers."""
    result = {"app_file": _app_file().exists(), "server_ready": False, "page_status": None,
              "webview_import": None, "webview_platform": None, "frozen": FROZEN, "platform": sys.platform}
    try:
        import webview  # noqa: F401

        result["webview_import"] = "ok"
        if sys.platform == "win32":
            import webview.platforms.winforms as winforms

            result["webview_platform"] = f"winforms, renderer {getattr(winforms, 'renderer', '?')}"
        elif sys.platform == "darwin":
            import webview.platforms.cocoa  # noqa: F401

            result["webview_platform"] = "cocoa"
    except Exception as e:  # recorded; the browser front end still works
        result["webview_platform" if result["webview_import"] else "webview_import"] = f"{type(e).__name__}: {e}"
    try:  # ChemDraw import (RDKit) works in the packaged program
        from msparser.structures import read_cdxml

        rows = read_cdxml('<?xml version="1.0" ?><CDXML><page id="1"><fragment id="2">'
                          '<n id="3" p="0 0"/><n id="4" p="14 0" Element="8"/><b id="5" B="3" E="4"/>'
                          '</fragment></page></CDXML>')
        result["chemdraw_import"] = "ok" if rows and rows[0]["formula"] == "CH4O" else f"unexpected: {rows}"
    except Exception as e:
        result["chemdraw_import"] = f"{type(e).__name__}: {e}"
    result["server_ready"] = server.ready()
    if result["server_ready"]:
        try:
            with _LOCAL.open(server.url, timeout=10) as r:
                result["page_status"] = r.status
        except OSError as e:
            result["page_status"] = str(e)
    Path(out).write_text(json.dumps(result, indent=2))
    ok = result["app_file"] and result["server_ready"] and result["page_status"] == 200 \
        and result["chemdraw_import"] == "ok"
    if sys.platform in ("win32", "darwin"):  # the application window must be possible there
        ok = ok and result["webview_import"] == "ok" and bool(result["webview_platform"]) \
            and "Error" not in str(result["webview_platform"])
    return 0 if ok else 1


def main() -> None:
    if len(sys.argv) > 2 and sys.argv[1] == "--serve":
        serve(int(sys.argv[2]), sys.argv[3:5])
        return
    _ensure_streams()
    extra = sys.argv[1:3]  # optional: a folder to open, and the mode
    server = Server(extra)
    try:
        smoke = os.environ.get("MSPARSER_SMOKE_TEST")
        if smoke:
            sys.exit(smoke_test(server, smoke))
        mode = os.environ.get("MSPARSER_UI", "window")
        if mode == "window":
            try:
                show_window(server)
                return
            except Exception as e:  # no usable window (e.g. WebView2 missing): use the browser
                print(f"application window not available ({type(e).__name__}: {e}); using the browser")
        if mode == "none":
            ready = server.ready()
            print(f"{APP_NAME} running at {server.url}" if ready else f"{APP_NAME} could not start; see {_log_path()}",
                  flush=True)
            server.proc.wait()
            return
        show_browser(server)
    finally:
        server.stop()


if __name__ == "__main__":
    main()
