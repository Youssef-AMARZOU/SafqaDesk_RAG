"""SafqaDesk.exe entry point (PyInstaller) [2026-11-30].

Starts the local server on 127.0.0.1 and opens the browser. If SafqaDesk is
already running, it only opens the browser. The console window stays open
while the app runs: closing it stops SafqaDesk.
"""

import socket
import sys
import webbrowser

PORT = 8765
URL = f"http://127.0.0.1:{PORT}/"

MESSAGES = {
    "fr": "SafqaDesk est lancé : {url}\nGardez cette fenêtre ouverte. Fermez-la pour quitter SafqaDesk.",
    "en": "SafqaDesk is running: {url}\nKeep this window open. Close it to quit SafqaDesk.",
    "ar": "SafqaDesk قيد التشغيل: {url}\nأبقِ هذه النافذة مفتوحة. أغلقها للخروج من SafqaDesk.",
    "zh": "SafqaDesk 正在运行：{url}\n请保持此窗口打开。关闭此窗口即退出 SafqaDesk。",
    "es": "SafqaDesk está en marcha: {url}\nMantenga esta ventana abierta. Ciérrela para salir de SafqaDesk.",
    "ru": "SafqaDesk запущен: {url}\nНе закрывайте это окно. Закройте его, чтобы выйти из SafqaDesk.",
}


def _port_in_use() -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex(("127.0.0.1", PORT)) == 0


def main():
    if _port_in_use():
        webbrowser.open(URL)
        return
    from safqadesk.server import default_lang, main as serve

    msg = MESSAGES.get(default_lang() or "fr", MESSAGES["fr"]).format(url=URL)
    try:  # UTF-8 console so Arabic, Chinese and Russian print
        import ctypes
        ctypes.windll.kernel32.SetConsoleOutputCP(65001)
        sys.stdout.reconfigure(encoding="utf-8")
    except Exception:
        pass
    try:
        print(msg, flush=True)
    except UnicodeEncodeError:
        print(MESSAGES["en"].format(url=URL), flush=True)
    sys.argv = [sys.argv[0], "--port", str(PORT)]
    serve()


if __name__ == "__main__":
    # PDFs are read in a child process (see ingest_pdf_safe); in the packaged
    # .exe the child must stop here instead of starting a second app [2026-12-01].
    import multiprocessing

    multiprocessing.freeze_support()
    main()
