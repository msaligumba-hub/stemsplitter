"""
Share the song on the local Wi-Fi: phones and tablets open a web page that
shows the lyrics, chords and tab in sync, and (with the PIN) works as a remote.

Runs a small web server inside the app while sharing is on. Nothing leaves
the local network.
"""
from __future__ import annotations

import json
import random
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from remote_page import PAGE

PORTS = range(8765, 8776)


def lan_ip() -> str:
    """This computer's address on the local network."""
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("10.255.255.255", 1))   # no packets are sent
        return s.getsockname()[0]
    except Exception:
        try:
            return socket.gethostbyname(socket.gethostname())
        except Exception:
            return "127.0.0.1"
    finally:
        s.close()


class WebShare:
    def __init__(self, on_command):
        """on_command(dict) is called (from the server thread) for remote actions;
        the app hands them to its main thread."""
        self.on_command = on_command
        self.server = None
        self.thread = None
        self.port = None
        self.pin = ""
        self.state_json = b'{"song_id": null, "song_rev": 0}'
        self.song_json = b"null"
        self.clients = {}
        self._lock = threading.Lock()

    @property
    def running(self):
        return self.server is not None

    @property
    def url(self):
        return f"http://{lan_ip()}:{self.port}/" if self.port else ""

    def start(self):
        if self.server:
            return
        self.pin = f"{random.randint(0, 9999):04d}"
        share = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, body: bytes, ctype="application/json"):
                self.send_response(code)
                self.send_header("Content-Type", ctype)
                self.send_header("Cache-Control", "no-store")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                path = self.path.split("?")[0]
                with share._lock:
                    share.clients[self.client_address[0]] = True
                if path in ("/", "/index.html"):
                    self._send(200, PAGE.encode("utf-8"), "text/html; charset=utf-8")
                elif path == "/api/state":
                    self._send(200, share.state_json)
                elif path == "/api/song":
                    self._send(200, share.song_json)
                else:
                    self._send(404, b'{"error": "not found"}')

            def do_POST(self):
                if self.path.split("?")[0] != "/api/cmd":
                    return self._send(404, b'{"error": "not found"}')
                try:
                    n = int(self.headers.get("Content-Length", "0"))
                    data = json.loads(self.rfile.read(min(n, 10000)) or b"{}")
                except Exception:
                    return self._send(400, b'{"error": "bad request"}')
                if str(data.get("pin", "")) != share.pin:
                    return self._send(403, b'{"error": "wrong PIN"}')
                if data.get("action") != "ping":
                    share.on_command(data)
                self._send(200, b'{"ok": true}')

        last = None
        for port in PORTS:
            try:
                self.server = ThreadingHTTPServer(("0.0.0.0", port), Handler)
                self.port = port
                break
            except OSError as e:
                last = e
        if not self.server:
            raise RuntimeError(f"Couldn't start sharing (no free network port): {last}")
        self.server.daemon_threads = True
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def stop(self):
        if self.server:
            srv = self.server
            self.server = None
            threading.Thread(target=lambda: (srv.shutdown(), srv.server_close()), daemon=True).start()
        self.port = None
        self.clients = {}

    @property
    def client_count(self):
        return len(self.clients)

    # the app calls these from its main thread
    def set_state(self, state: dict):
        self.state_json = json.dumps(state).encode("utf-8")

    def set_song(self, song: dict | None):
        self.song_json = json.dumps(song).encode("utf-8")
