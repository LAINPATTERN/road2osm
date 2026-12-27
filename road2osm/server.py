# road2osm - telefon kaydından OpenStreetMap için yol önerisi
# Copyright (C) 2026 Ejderhan Sarp Bayram
# SPDX-License-Identifier: GPL-3.0-only
"""İnceleme uygulamasının yerel sunucusu. Yalnızca bu bilgisayardan erişilir."""

import json
import sys
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

from .labels import LabelError, Store
from .osm import Checker, OsmError
from .recording import RecordingError
from .review import Library

PORT = 8765
WEB = Path(__file__).parent / "web"
# Windows'ta mimetypes kayıt defterinden okur ve .js için yanlış tür verebilir.
TYPES = {".html": "text/html", ".js": "text/javascript", ".css": "text/css"}
FILES = {
    f"/{file.relative_to(WEB).as_posix()}": file for file in WEB.rglob("*") if file.suffix in TYPES
}
MAX_BODY = 64 * 1024
MAX_PASSES = 3
LENGTHS = {"10": 10.0, "25": 25.0, "100": 100.0}  # GPS daha kısasını ayıramaz
CSP = "default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; style-src 'self' 'unsafe-inline'"


class Server(ThreadingHTTPServer):
    daemon_threads = True
    # Windows'ta bu açık kalırsa iki program aynı kapıyı paylaşabilir.
    allow_reuse_address = sys.platform != "win32"

    def __init__(self, root, port=0):
        super().__init__(("127.0.0.1", port), Handler)
        self.library = Library(root)
        self.labels = Store(Path(root) / "labels.json")
        self.osm = Checker(Path(root) / "osm.json", self.labels)
        self.hosts = {f"127.0.0.1:{self.server_port}", f"localhost:{self.server_port}"}

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}/"


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):
        self._answer(self._get)

    def do_POST(self):
        self._answer(self._post)

    def _answer(self, action):
        # Başka bir web sitesinin tarayıcı üzerinden kayıtlara ulaşmasını engeller.
        origin = self.headers.get("Origin")
        if self.headers.get("Host") not in self.server.hosts or (
            origin and urlsplit(origin).netloc not in self.server.hosts
        ):
            return self._send(403, {"error": "forbidden"})
        try:
            action(urlsplit(self.path))
        except (RecordingError, LabelError, OsmError) as error:
            self._send(400, {"error": str(error)})
        except (BrokenPipeError, ConnectionResetError):
            pass
        except Exception as error:  # sayfa sonsuza dek beklemesin
            self._send(500, {"error": f"unexpected error: {error}"})
            raise

    def _get(self, url):
        query = parse_qs(url.query)
        if url.path == "/api/recordings":
            return self._send(200, self.server.library.list())
        if url.path == "/api/osm":
            return self._send(200, self.server.osm.report())
        if url.path == "/api/review":
            names = list(dict.fromkeys(query.get("id", [])))[:MAX_PASSES]
            if not names:
                raise RecordingError("no recording chosen")
            length = LENGTHS.get(query.get("length", [""])[0], 25.0)
            return self._send(200, self.server.library.review(names, length))
        if url.path == "/api/bumps":
            name = query.get("id", [""])[0]
            labels = self.server.labels.on_route(self.server.library.route(name), name)
            return self._send(200, self.server.library.bumps(name, labels))
        if url.path == "/api/labels":
            name = query.get("id", [""])[0]
            return self._send(200, self._labels(self.server.library.route(name), name))
        file = FILES.get("/index.html" if url.path == "/" else url.path)
        if file is None:
            return self._send(404, {"error": "not found"})
        self._send(200, file.read_bytes(), TYPES[file.suffix])

    def _post(self, url):
        size = int(self.headers.get("Content-Length") or 0)
        if self.headers.get_content_type() != "application/json" or size > MAX_BODY:
            return self._send(400, {"error": "bad request"})
        try:
            data = json.loads(self.rfile.read(size))
        except ValueError:
            data = None
        if not isinstance(data, dict):
            return self._send(400, {"error": "bad request"})
        if url.path == "/api/osm/check":
            self.server.osm.check()
            return self._send(200, self.server.osm.report())
        if url.path == "/api/osm/merge":
            self.server.labels.merge([str(item) for item in data.get("ids") or []])
            return self._send(200, self.server.osm.report())
        name = str(data.get("recording", ""))
        if url.path == "/api/roads":
            self.server.library.rename(name, str(data.get("name") or ""))
            return self._send(200, self.server.library.list())
        route = self.server.library.route(name)
        label_id = None
        mark = data.get("mark")  # telefondan gelen işaret onaylanıyor ya da siliniyor
        if url.path == "/api/labels":
            label_id = self.server.labels.save(route, name, data)
            if isinstance(mark, str):
                self.server.labels.finish(mark)
        elif url.path == "/api/marks" and isinstance(mark, str):
            self.server.labels.finish(mark, undo=data.get("undo") is True)
        elif url.path == "/api/labels/delete":
            self.server.labels.delete(data.get("id"))
        else:
            return self._send(404, {"error": "not found"})
        self._send(200, {"id": label_id, "labels": self._labels(route, name)})

    def _labels(self, route, name):
        server = self.server
        waiting = server.labels.pending(server.library.marks(name))
        return sorted(server.labels.on_route(route, name) + waiting, key=lambda label: label["start_m"])

    def _send(self, status, body, content_type="application/json"):
        if not isinstance(body, bytes):
            body = json.dumps(body, allow_nan=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", f"{content_type}; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Security-Policy", CSP)
        self.send_header("X-Content-Type-Options", "nosniff")
        # Harita sunucusu hangi uygulamadan gelindiğini görmek ister; yalnızca adres kökü gider.
        self.send_header("Referrer-Policy", "strict-origin-when-cross-origin")
        self.end_headers()
        self.wfile.write(body)


def run(root):
    try:
        server = Server(root, PORT)
    except OSError:
        server = Server(root)
    print(f"road2osm is open at {server.url}\nPress Ctrl+C to close it.")
    webbrowser.open(server.url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
    return 0
