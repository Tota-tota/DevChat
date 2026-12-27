import base64
import hmac
import ipaddress
import json
import re
import sqlite3
import threading
import urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .export import safe_export_filename
from .upstream import ChatError


UI = Path(__file__).resolve().parents[1] / "ui"
ASSETS = {"/": ("index.html", "text/html"), "/style.css": ("style.css", "text/css"),
          "/chat.js": ("chat.js", "text/javascript"),
          "/markdown.js": ("markdown.js", "text/javascript")}


class DevChatServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, handler, tls=None, network=None):
        self.tls = tls
        self.network = network
        self.slots = threading.BoundedSemaphore(16)
        super().__init__(address, handler)

    def verify_request(self, request, client_address):
        return self.network is None or ipaddress.IPv4Address(client_address[0]) in self.network

    def process_request(self, request, client_address):
        if not self.slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self.slots.release()
            raise

    def process_request_thread(self, request, client_address):
        try:
            request.settimeout(8)
            if self.tls is not None:
                try:
                    request = self.tls.wrap_socket(request, server_side=True)
                except OSError:
                    request.close()
                    return
            super().process_request_thread(request, client_address)
        finally:
            self.slots.release()


PC_ONLY = re.compile(r"/api/(?:keys|(?:gemini|openrouter)/model|projects/\d+/(?:cloud|gemini-reserve|share-history|auto-search|share-memory))")


class RequestHandler(BaseHTTPRequestHandler):
    server_version = "DevChat"
    sys_version = ""

    def log_message(self, *_args):
        pass

    def write(self, status, raw, mime, filename=None):
        self.send_response(status)
        self.send_header("Content-Type", mime + "; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        if filename is not None:
            encoded_name = urllib.parse.quote(filename, safe="")
            self.send_header(
                "Content-Disposition",
                f'attachment; filename="devchat-chat.md"; filename*=UTF-8\'\'{encoded_name}',
            )
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        self.send_header("Content-Security-Policy", "default-src 'self'; object-src 'none'; "
                         "img-src 'self' blob: data:; base-uri 'none'; frame-ancestors 'none'; form-action 'none'")
        self.end_headers()
        try:
            self.wfile.write(raw)
        except (BrokenPipeError, ConnectionResetError):
            return

    def json(self, status, data):
        self.write(status, json.dumps(data, ensure_ascii=False).encode(), "application/json")

    def allowed(self):
        port = self.server.server_address[1]
        if self.lan_address:
            return any(self.headers.get("Host", "").lower() == f"{name}:{port}"
                       for name in (self.lan_address, self.dns) if name)
        return self.headers.get("Host") in {f"127.0.0.1:{port}", f"localhost:{port}"}

    def authenticated(self):
        if self.credential is None or hmac.compare_digest(
            self.headers.get("Authorization", "").encode("latin-1"),
            self.credential.encode("ascii"),
        ):
            return True
        self.send_response(401)
        self.send_header("WWW-Authenticate", 'Basic realm="DevChat"')
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", "0")
        self.end_headers()
        return False

    def do_GET(self):
        if not self.allowed():
            self.json(403, {"error": "Используй адрес приложения на своём ПК."})
            return
        if not self.authenticated():
            return
        path = urllib.parse.urlsplit(self.path).path
        if path in ASSETS:
            filename, mime = ASSETS[path]
            self.write(200, (UI / filename).read_bytes(), mime)
        elif path == "/api/state":
            self.json(200, self.app.state())
        elif match := re.fullmatch(r"/api/projects/(\d+)/memory", path):
            notes = self.app.project_notes(int(match[1]))
            if notes is None:
                self.json(404, {"error": "Проект не найден."})
            else:
                self.json(200, {"notes": notes})
        elif match := re.fullmatch(r"/api/chats/(\d+)/export", path):
            exported = self.app.export_chat(int(match[1]))
            if exported is None:
                self.json(404, {"error": "Чат не найден."})
            else:
                title, markdown = exported
                self.write(200, markdown.encode("utf-8"), "text/markdown", safe_export_filename(title))
        elif match := re.fullmatch(r"/api/chats/(\d+)", path):
            self.json(200, {"messages": self.app.messages(int(match[1]))})
        else:
            self.json(404, {"error": "Страница не найдена."})

    def do_POST(self):
        if not self.accepts_json_post():
            self.json(403, {"error": "Запрос разрешён только из окна приложения."})
            return
        if not self.authenticated():
            return
        try:
            self.handle_json_post()
        except ChatError as error:
            self.json(400, {"error": str(error)})
        except (KeyError, ValueError, TypeError, AttributeError, OverflowError):
            self.json(400, {"error": "Проверь заполненные поля."})
        except sqlite3.Error:
            self.json(503, {"error": "История временно недоступна. Попробуй ещё раз."})
        except TimeoutError:
            self.close_connection = True

    def accepts_json_post(self):
        return (self.allowed()
                and self.headers.get("Origin") == f"{self.scheme}://{self.headers.get('Host')}"
                and self.headers.get_content_type() == "application/json")

    def handle_json_post(self):
        path = urllib.parse.urlsplit(self.path).path
        if self.lan_address and PC_ONLY.fullmatch(path):
            self.json(403, {"error": "Измени ключи и разрешения поставщиков в DevChat на Windows-ПК."})
            return
        data = self.read_json_body(path)
        if data is not None:
            self.send_post_result(self.app.post(path, data))

    def read_json_body(self, path):
        lengths = self.headers.get_all("Content-Length") or []
        if self.headers.get_all("Transfer-Encoding") or len(lengths) != 1 or not re.fullmatch(r"[0-9]{1,8}", lengths[0]):
            self.json(400, {"error": "Неверный размер запроса."})
            return
        length = int(lengths[0])
        limit = 2_900_000 if re.fullmatch(r"/api/chats/\d+/messages", path) else 64 * 1024
        if not 0 < length <= limit:
            self.json(413, {"error": "Сообщение слишком большое."})
            return
        data = json.loads(self.rfile.read(length))
        if not isinstance(data, dict):
            raise ValueError
        return data

    def send_post_result(self, result):
        if result is None:
            self.json(404, {"error": "Действие не найдено."})
        else:
            self.json(200, result)


def handler_for(app, lan_address=None, password=None, dns=None):
    scheme = "https" if lan_address else "http"
    credential = ("Basic " + base64.b64encode(f"devchat:{password}".encode()).decode()
                  if lan_address else None)
    class Handler(RequestHandler):
        pass

    Handler.app = app
    Handler.lan_address = lan_address
    Handler.dns = dns
    Handler.scheme = scheme
    Handler.credential = credential
    return Handler
