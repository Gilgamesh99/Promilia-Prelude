"""A loopback-only HTTP bridge for the desktop window."""

import hmac
import json
import logging
import mimetypes
import os
import re
import secrets
import socket
import sqlite3
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from backgrounds import valid_header
import game
import native
import thumbnails

MAX_BODY = 64 * 1024 * 1024
MIME = {".svg": "image/svg+xml", ".js": "text/javascript", ".css": "text/css", ".html": "text/html", ".webp": "image/webp",
        ".woff2": "font/woff2", ".avif": "image/avif", ".ico": "image/x-icon", ".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg"}


def byte_range(value, size):
    """Return an inclusive single byte range, or None for a full response."""
    if value is None:
        return None
    match = re.fullmatch(r"bytes=([0-9]{0,20})-([0-9]{0,20})", value.strip(), re.I)
    if not match or not any(match.groups()) or size == 0:
        raise ValueError
    first, last = match.groups()
    if not first:
        suffix = int(last)
        if suffix == 0:
            raise ValueError
        return max(0, size - suffix), size - 1
    start = int(first)
    end = min(int(last), size - 1) if last else size - 1
    if start > end:
        raise ValueError
    return start, end


class LocalServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    # Cold WebView2 windows open parallel connections for styles, fonts and modules.
    request_queue_size = 64

    def __init__(self, app, web_root):
        super().__init__(("127.0.0.1", 0), Handler)
        self.app = app
        self.web_root = Path(web_root).resolve()
        self.key = secrets.token_urlsafe(32)
        self.authority = "127.0.0.1:" + str(self.server_port)
        self.url = "http://" + self.authority
        self.windows = {}
        self.window_lock = threading.Lock()
        self.last_change = time.monotonic()
        self.had_window = False
        self.desktop = None

    def open_window(self):
        with self.window_lock:
            self.last_change = time.monotonic()
            if self.desktop is not None and self.desktop.poll() is None:
                native.focus_window(self.desktop.pid)
                return
            self.desktop = native.app_window(self.url, self.app.data_dir, self.app.store.appearance()["theme"])
            if self.desktop is not None:
                threading.Thread(target=self.wait_for_desktop, args=(self.desktop,), daemon=True,
                                 name="desktop-process").start()

    def wait_for_desktop(self, process):
        code = process.wait()
        with self.window_lock:
            if self.desktop is not process:
                return
            self.desktop = None
            self.had_window = code == 0
            self.last_change = time.monotonic()
            if code != 0:
                logging.warning("Native window exited with code %s, opening the default browser", code)
                try:
                    native.browser_window(self.url)
                except OSError:
                    logging.exception("Could not open the fallback browser")

    def window_event(self, action, identifier):
        if not isinstance(identifier, str) or not re.fullmatch(r"[a-zA-Z0-9-]{1,64}", identifier):
            raise ValueError("窗口标识无效。")
        with self.window_lock:
            self.last_change = time.monotonic()
            self.had_window = True
            if action == "window.close":
                self.windows.pop(identifier, None)
            else:
                self.windows[identifier] = self.last_change

    def watch_windows(self):
        while True:
            time.sleep(2)
            now = time.monotonic()
            with self.window_lock:
                self.windows = {key: at for key, at in self.windows.items() if now - at < 900}
                idle = self.desktop is None and not self.windows and now - self.last_change > (6 if self.had_window else 180)
            if idle and not self.app.running():
                self.shutdown()
                return


class Handler(BaseHTTPRequestHandler):
    server_version = "PromiliaPrelude"
    sys_version = ""
    protocol_version = "HTTP/1.1"
    disable_nagle_algorithm = True

    def setup(self):
        super().setup()
        self.connection.settimeout(30)

    def log_message(self, format, *args):
        pass

    def headers_for(self, status, mime, size, extra=()):
        self.send_response(status)
        if self.close_connection:
            self.send_header("Connection", "close")
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(size))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Cross-Origin-Resource-Policy", "same-origin")
        remote_images = "" if getattr(self.server.app, "offline", False) else " https:"
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
                         f"img-src 'self' data: blob:{remote_images}; media-src 'self'; font-src 'self'; "
                         "connect-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'")
        for name, value in extra:
            self.send_header(name, value)
        self.end_headers()

    def send_bytes(self, status, mime, value):
        self.headers_for(status, mime, len(value))
        if self.command != "HEAD":
            self.wfile.write(value)

    def send_json(self, status, value):
        self.send_bytes(status, "application/json; charset=utf-8", json.dumps(value, ensure_ascii=False, allow_nan=False).encode())

    def reject_request(self, status, message):
        self.close_connection = True
        self.send_json(status, {"ok": False, "error": message})
        if self.command != "POST":
            return
        # Closing a Windows socket with an unread body can reset the connection
        # before the browser receives its error. Send the response first, then
        # give a small pending upload a bounded opportunity to finish.
        try:
            self.connection.shutdown(socket.SHUT_WR)
            remaining = min(int(self.headers.get("Content-Length", "0")), 64 * 1024)
            deadline = time.monotonic() + 0.5
            while remaining > 0 and (timeout := deadline - time.monotonic()) > 0:
                self.connection.settimeout(timeout)
                block = self.rfile.read1(min(remaining, 8192))
                if not block:
                    break
                remaining -= len(block)
        except (OSError, ValueError):
            pass

    def trusted_host(self):
        if self.headers.get("Host") != self.server.authority:
            self.reject_request(403, "请求来自未知主机。")
            return False
        return True

    def do_HEAD(self):
        self.do_GET()

    def send_stream(self, stream, count):
        # A file can grow or shrink after stat. Never allow leftover bytes to
        # reach the next response on the same HTTP/1.1 connection.
        if self.command == "HEAD":
            return
        while count:
            block = stream.read(min(256 * 1024, count))
            if not block:
                self.close_connection = True
                return
            self.wfile.write(block)
            count -= len(block)

    def serve_background(self, identifier, preview=False):
        file, mime = self.server.app.background_file(identifier, preview)
        before = game._file(file)
        if not before:
            raise FileNotFoundError
        with file.open("rb") as stream:
            opened = os.fstat(stream.fileno())
            if game._identity(opened) != game._identity(before) or not valid_header(stream.read(64), mime):
                raise FileNotFoundError
            stream.seek(0)
            size = opened.st_size
            headers = [("Accept-Ranges", "bytes")]
            try:
                requested = byte_range(self.headers.get("Range"), size)
            except ValueError:
                self.headers_for(416, mime, 0, headers + [("Content-Range", f"bytes */{size}")])
                return
            if requested is None:
                self.headers_for(200, mime, size, headers)
                self.send_stream(stream, size)
                return
            start, end = requested
            count = end - start + 1
            headers.append(("Content-Range", f"bytes {start}-{end}/{size}"))
            self.headers_for(206, mime, count, headers)
            stream.seek(start)
            self.send_stream(stream, count)

    def do_GET(self):
        if not self.trusted_host():
            return
        if "Transfer-Encoding" in self.headers or self.headers.get_all("Content-Length", []) not in ([], ["0"]):
            self.reject_request(400, "读取资源时无需发送请求正文。")
            return
        try:
            path = unquote(urlsplit(self.path).path)
            if path == "/health":
                self.send_json(200, {"app": "promilia-prelude", "pid": os.getpid(),
                                     "offline": getattr(self.server.app, "offline", False)})
                return
            if path in ("/", "/index.html"):
                template = (self.server.web_root / "index.html").read_text(encoding="utf-8")
                appearance = self.server.app.store.appearance()
                page = (template.replace("__PRELUDE_KEY__", self.server.key)
                        .replace("__PRELUDE_MODE__", appearance["theme"])
                        .replace("__PRELUDE_RAIL__", appearance["rail"])
                        .replace("__PRELUDE_MATERIAL__", appearance["material"]))
                self.send_bytes(200, "text/html; charset=utf-8", page.encode())
                return
            if path.startswith("/api/media/"):
                if self.headers.get("Sec-Fetch-Site") == "cross-site":
                    self.send_json(403, {"ok": False, "error": "此媒体仅供本地窗口访问。"})
                    return
                kind, _, identifier = path.removeprefix("/api/media/").partition("/")
                if kind in ("background", "preview"):
                    self.serve_background(identifier, preview=kind == "preview")
                    return
                if kind not in ("hero", "shot", "thumb"):
                    raise FileNotFoundError
                app = self.server.app
                candidate = (game.media_path(app.store.settings(), "hero", identifier) if kind == "hero"
                             else game.media_path(app.gallery_settings(), "shot", identifier))
                if not candidate:
                    raise FileNotFoundError
                file = Path(candidate)
                info = game._file(file, game._MAX_IMAGE)
                if not info or (kind != "hero" and game._shot_id(file, info) != identifier):
                    raise FileNotFoundError
                if kind == "thumb":
                    preview = thumbnails.screenshot(file, MIME[file.suffix.lower()], info)
                    if preview:
                        self.send_bytes(200, "image/webp", preview)
                        return
            else:
                info = None
                file = (self.server.web_root / path.lstrip("/")).resolve()
                if not file.is_relative_to(self.server.web_root):
                    raise FileNotFoundError
            mime = MIME.get(file.suffix.lower()) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
            with file.open("rb") as stream:
                opened = os.fstat(stream.fileno())
                if info and (opened.st_nlink != 1 or game._identity(opened) != game._identity(info)):
                    raise FileNotFoundError
                size = opened.st_size
                self.headers_for(200, mime, size)
                self.send_stream(stream, size)
        except (FileNotFoundError, IsADirectoryError, PermissionError, ValueError):
            self.send_json(404, {"ok": False, "error": "找不到该资源。"})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass

    def do_POST(self):
        if not self.trusted_host():
            return
        if "Transfer-Encoding" in self.headers or len(self.headers.get_all("Content-Length", [])) != 1:
            self.reject_request(400, "请求长度无效。")
            return
        if self.path != "/api":
            self.reject_request(404, "找不到该操作。")
            return
        if (self.headers.get("Origin") not in (None, self.server.url)
                or not hmac.compare_digest(self.headers.get("X-Prelude-Key", "").encode(), self.server.key.encode())):
            self.reject_request(403, "窗口已失效，请重新打开星原序曲。")
            return
        if self.headers.get_content_type() != "application/json":
            self.reject_request(415, "请求格式必须为 JSON。")
            return
        try:
            length = self.headers["Content-Length"]
            if not re.fullmatch(r"[0-9]{1,10}", length):
                self.reject_request(400, "请求长度无效。")
                return
            size = int(length)
            if size < 1 or size > MAX_BODY:
                self.reject_request(413, "文件过大或为空，单次请求上限为 64 MiB。")
                return
            try:
                content = self.rfile.read(size)
            except OSError:
                self.close_connection = True
                return
            if len(content) != size:
                self.reject_request(400, "请求未接收完整。")
                return
            request = json.loads(content)
            if not isinstance(request, dict) or not isinstance(request.get("action"), str):
                raise ValueError("请求格式无效。")
            action, payload = request["action"], request.get("payload", {})
            if not isinstance(payload, dict):
                raise ValueError("操作参数无效。")
            if action == "window.open":
                self.server.open_window()
                data = {}
            elif action in ("window.ping", "window.close"):
                self.server.window_event(action, payload.get("id"))
                data = {}
            else:
                data = self.server.app.handle(action, payload)
            self.send_json(200, {"ok": True, "data": data})
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except (ValueError, OSError, sqlite3.IntegrityError) as exc:
            self.send_json(400, {"ok": False, "error": str(exc) or "操作未能完成。"})
        except Exception:
            logging.exception("Local interface action failed")
            self.send_json(500, {"ok": False, "error": "操作未完成，请检查本地数据目录中的 prelude.log。"})
