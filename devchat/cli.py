import argparse
import os
import threading
import webbrowser
from pathlib import Path

from .application import App
from .http_server import DevChatServer, handler_for
from .wifi import watch_wifi


DATA = Path(os.getenv("LOCALAPPDATA", Path.home() / ".local" / "share")) / "DevChat"


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--data-dir", type=Path, default=DATA)
    parser.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()
    args.data_dir.mkdir(parents=True, exist_ok=True)
    store = None
    if os.name == "nt":
        from .windows_credentials import WindowsCredentials

        store = WindowsCredentials()
    try:
        app = App(args.data_dir / "history.sqlite3", credential_store=store)
    except (OSError, ValueError):
        parser.exit(1, "DevChat: не удалось открыть данные приложения или загрузить ключи Windows.\n")
    stop = threading.Event()
    with DevChatServer(("127.0.0.1", args.port), handler_for(app)) as server:
        url = f"http://127.0.0.1:{server.server_port}"
        print(f"DevChat: {url}", flush=True)
        if not args.no_browser:
            threading.Timer(0.3, webbrowser.open, args=(url,)).start()
        threading.Thread(target=watch_wifi, args=(app, args.data_dir, stop), daemon=True).start()
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            return
        finally:
            stop.set()
