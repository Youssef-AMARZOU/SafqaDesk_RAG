"""SafqaDesk desktop entry point: its own Windows window, no browser [2026-12-06].

The app's server still runs inside this process on 127.0.0.1 (loopback only, never
reachable from another computer); the user only sees a native window (pywebview on
Microsoft Edge WebView2, built into Windows 10/11). Closing the window quits SafqaDesk.
If SafqaDesk is already running, the window opens on that instance.
"""

import socket
import sys
import threading
import time
from pathlib import Path

PORT = 8765
URL = f"http://127.0.0.1:{PORT}/"


def _port_in_use() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def _start_server():
    import uvicorn

    from safqadesk.server import app

    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=PORT, log_level="warning"))
    threading.Thread(target=server.run, daemon=True).start()
    for _ in range(200):  # up to 20 s
        if server.started:
            return server
        time.sleep(0.1)
    raise RuntimeError("Le serveur interne de SafqaDesk n'a pas démarré.")


def main():
    import webview

    server = None if _port_in_use() else _start_server()
    webview.settings["ALLOW_DOWNLOADS"] = True  # BPDE audit export (.xlsx)
    webview.settings["SHOW_DEFAULT_MENUS"] = False
    storage = Path.home() / "AppData" / "Local" / "SafqaDesk" / "webview"  # keeps theme and language
    storage.mkdir(parents=True, exist_ok=True)
    icon = Path(getattr(sys, "_MEIPASS", Path(__file__).parent)) / "safqadesk.ico"
    webview.create_window("SafqaDesk", URL, width=1440, height=880, min_size=(1000, 640), text_select=True)
    webview.start(private_mode=False, storage_path=str(storage), icon=str(icon) if icon.exists() else None)
    if server:
        server.should_exit = True


if __name__ == "__main__":
    # PDFs are read in a child process (see ingest_pdf_safe); in the packaged
    # .exe the child must stop here instead of opening a second window.
    import multiprocessing

    multiprocessing.freeze_support()
    main()
