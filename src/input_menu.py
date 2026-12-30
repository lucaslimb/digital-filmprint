"""Serve the journal's local source picker."""
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from secrets import token_urlsafe
from threading import Lock
from time import monotonic
from urllib.parse import parse_qs, urlsplit
from zipfile import BadZipFile

from .filmprint import generate_journal
from .letterboxd_input import load_export, load_member

MAX_UPLOAD = 16 * 1024 * 1024


def serve_menu(port, scraper_url):
    page = Path(__file__).with_name("input_menu.html").read_bytes()
    build_lock = Lock()
    reports = {}

    class MenuHandler(BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.connection.settimeout(30)

        def respond(self, status, content, content_type="text/plain"):
            self.send_response(status)
            self.send_header("Content-Type", f"{content_type}; charset=utf-8")
            self.send_header("Content-Length", str(len(content)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.end_headers()
            self.wfile.write(content)

        def local_request(self):
            host = self.headers.get("Host")
            return host in {f"127.0.0.1:{self.server.server_port}", f"localhost:{self.server.server_port}"}

        def do_GET(self):
            if not self.local_request():
                return self.respond(403, b"Open this menu from the local address.")
            if self.path == "/":
                return self.respond(200, page, "text/html")
            if (report := reports.get(self.path)) is not None:
                return self.respond(200, report, "text/html")
            self.respond(404, b"Page not found.")

        def do_POST(self):
            origin = f"http://{self.headers.get('Host')}"
            if not self.local_request() or self.headers.get("Origin") != origin:
                return self.respond(403, b"Open this menu from the local address.")
            target = urlsplit(self.path)
            if target.path not in {"/file", "/member"}:
                return self.respond(404, b"Page not found.")
            try:
                size = int(self.headers.get("Content-Length", "0"))
                if not 0 < size <= (MAX_UPLOAD if target.path == "/file" else 256):
                    return self.respond(413, b"Choose a nonempty file up to 16 MB or enter a username.")
                body = self.rfile.read(size)
                if len(body) != size:
                    return self.respond(400, b"The upload was incomplete.")
            except (ValueError, TimeoutError):
                return self.respond(400, b"The upload could not be read.")

            # The report builder uses a shared TMDB cache.
            if not build_lock.acquire(blocking=False):
                return self.respond(409, b"A journal is already being built. Try again when it finishes.")
            try:
                self.build_report(target, body)
            except (BrokenPipeError, ConnectionResetError):
                self.log_message("Browser disconnected during journal generation.")
            finally:
                build_lock.release()

        def build_report(self, target, body):
            started = monotonic()
            stream = self.headers.get("Accept") == "application/x-ndjson"
            if stream:
                self.send_response(200)
                self.send_header("Content-Type", "application/x-ndjson; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Content-Type-Options", "nosniff")
                self.end_headers()

            def send(**event):
                self.wfile.write(json.dumps(event, ensure_ascii=False).encode("utf-8") + b"\n")
                self.wfile.flush()

            def progress(message):
                self.log_message("%s", message)
                if stream:
                    send(progress=message)

            try:
                if target.path == "/file":
                    filename = parse_qs(target.query).get("name", [""])[0]
                    data = load_export(BytesIO(body), filename, max_csv_size=MAX_UPLOAD)
                else:
                    data = load_member(body.decode("utf-8"), scraper_url, progress=progress)
                progress("Building the journal and enriching film metadata…")
                html = generate_journal(data).encode("utf-8")
            except (ValueError, BadZipFile, KeyError, OverflowError) as exc:
                message = f"Could not build the journal. {exc}"
                self.log_error("%s", message)
                if stream:
                    return send(error=message)
                return self.respond(400, message.encode("utf-8"))
            self.log_message("Journal ready in %.1f seconds.", monotonic() - started)
            if stream:
                url = f"/report/{token_urlsafe(12)}"
                reports[url] = html
                if len(reports) > 4:
                    del reports[next(iter(reports))]
                return send(report=url)
            self.respond(200, html, "text/html")

    with ThreadingHTTPServer(("127.0.0.1", port), MenuHandler) as server:
        print(f"Open http://127.0.0.1:{server.server_port}/ to choose a Letterboxd source.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
