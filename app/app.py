"""Run Reelink on Windows. The UI is served only over loopback."""
import ctypes
import hmac
import json
import os
from pathlib import Path
import re
import secrets
import sys
import threading
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

ROOT = Path(__file__).resolve().parent
# The official embedded distribution isolates sys.path.
sys.path.insert(0, str(ROOT))


class Panel(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, status, content, kind="application/json"):
        if isinstance(content, dict):
            content = json.dumps(content).encode()
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy",
            "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
            "img-src 'self' https:; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'; form-action 'none'")
        self.send_header("Content-Length", str(len(content)))
        self.end_headers()
        self.wfile.write(content)

    def local(self):
        return self.headers.get("Host") == self.server.host

    def authorized(self):
        key = self.headers.get("X-Reelink", "")
        return (self.local() and key.isascii() and hmac.compare_digest(key, self.server.token)
                and self.headers.get("Origin",self.server.origin) == self.server.origin)

    def do_GET(self):
        assets = {"/":("panel.html","text/html; charset=utf-8"),
                  "/panel.js":("panel.js","text/javascript; charset=utf-8"),
                  "/panel.css":("panel.css","text/css; charset=utf-8"),
                  "/play.png":("badges/reelink_play.png","image/png"),
                  "/pause.png":("badges/reelink_pause.png","image/png"),
                  "/reel.svg":("reel.svg","image/svg+xml")}
        if self.local() and self.path in assets:
            filename, kind = assets[self.path]
            return self.reply(200,(ROOT/filename).read_bytes(),kind)
        if self.path == "/state" and self.authorized():
            return self.reply(200,self.server.bridge.snapshot())
        self.reply(403,{})

    def do_POST(self):
        if not self.authorized() or self.headers.get_content_type() != "application/json":
            return self.reply(403,{})
        bridge = self.server.bridge
        try:
            size = int(self.headers.get("Content-Length","0"))
            if not 0 < size <= 8192:
                raise ValueError("Invalid request length.")
            values = json.loads(self.rfile.read(size))
            if not isinstance(values, dict):
                raise ValueError("Invalid request.")
            if self.path == "/settings":
                bridge.configure(values)
            elif self.path == "/correct":
                bridge.correct(values)
            elif self.path == "/quit":
                self.reply(200, {})
                bridge.shutdown.set()
                return
            else:
                return self.reply(404, {})
        except (ValueError,TypeError) as exc:
            return self.reply(400,dict(error=str(exc)))
        except OSError:
            return self.reply(500,dict(error="Could not save settings in LocalAppData."))
        self.reply(200,bridge.snapshot())


def server_for(bridge):
    server = ThreadingHTTPServer(("127.0.0.1",0), Panel)
    server.bridge = bridge
    server.host = "127.0.0.1:" + str(server.server_port)
    server.origin = "http://" + server.host
    server.token = secrets.token_urlsafe(32)
    return server


def run(folder):
    import msvcrt
    import time
    from bridge import Bridge
    from windows import tray
    folder.mkdir(exist_ok=True,parents=True)
    link = folder/"session.txt"
    lock = (folder/"instance.lock").open("a+b")
    try:
        lock.seek(0)
        msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
    except OSError:
        for _ in range(20):
            if link.exists():
                url = link.read_text(encoding="ascii")
                if re.fullmatch(r"http://127\.0\.0\.1:[0-9]{1,5}/#[a-zA-Z0-9_-]{43}",url):
                    webbrowser.open(url)
                    return
            time.sleep(.1)
        raise RuntimeError("Reelink is already running. Click its yellow icon in the system tray.")
    bridge = Bridge(folder/"settings.json")
    with server_for(bridge) as server:
        url = server.origin + "/#" + server.token
        link.write_text(url,encoding="ascii")
        worker = threading.Thread(target=bridge.run, daemon=True)
        worker.start()
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            if "--quiet" not in sys.argv or not bridge.config["client_id"]:
                webbrowser.open(url)
            tray(url, bridge)
        finally:
            bridge.shutdown.set()
            bridge.wake.set()
            server.shutdown()
            worker.join(9)
            link.unlink(missing_ok=True)
            lock.close()


if __name__ == "__main__":
    if os.name != "nt":
        sys.exit("Reelink needs Windows 10 or 11.")
    try:
        run(Path(os.environ["LOCALAPPDATA"])/"Reelink")
    except Exception as exc:
        import traceback
        ctypes.windll.user32.MessageBoxW(None, traceback.format_exc()[-1200:], "Reelink could not start", 16)
        sys.exit(1)
