#!/usr/bin/env python3
"""Leg control. Run `python3 run.py`, or `python3 run.py --sim` with no hardware."""
import argparse
import json
import mimetypes
import os
import signal
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlsplit

from legctl.engine import Engine, Refused
from legctl.moves import outlines

ROOT = os.path.dirname(os.path.abspath(__file__))
WEB = os.path.join(ROOT, "web")
mimetypes.add_type("text/javascript", ".js")     # Windows registries often get this wrong


def make_handler(engine, stopping):
    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"
        disable_nagle_algorithm = True
        timeout = 30

        def log_message(self, *args):
            pass

        def reply(self, code, body, kind="application/json"):
            if not isinstance(body, bytes):
                body = json.dumps(body).encode()
            self.send_response(code)
            self.send_header("Content-Type", kind)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):
            path = urlsplit(self.path).path
            if path == "/events":
                return self.events()
            if path == "/geometry":
                return self.reply(200, engine.leg.g)
            if path == "/outlines":
                return self.reply(200, outlines())
            full = os.path.realpath(os.path.join(WEB, path.lstrip("/") or "index.html"))
            if not full.startswith(WEB + os.sep) or not os.path.isfile(full):
                return self.reply(404, {"error": "Not found"})
            with open(full, "rb") as f:
                self.reply(200, f.read(), mimetypes.guess_type(full)[0] or "application/octet-stream")

        def events(self):
            self.close_connection = True
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "close")
            self.end_headers()
            try:
                while not stopping.is_set():
                    self.wfile.write(b"data: " + json.dumps(engine.state()).encode() + b"\n\n")
                    stopping.wait(0.04)
            except OSError:
                pass                               # page closed

        def do_POST(self):
            size = int(self.headers.get("Content-Length") or 0)
            if size > 4096:
                self.close_connection = True
                return self.reply(413, {"error": "Too big"})
            raw = self.rfile.read(size)
            # Another website open in the same browser must not be able to move the leg.
            origin = self.headers.get("Origin")
            if (origin and urlsplit(origin).netloc != self.headers.get("Host")) or \
                    self.headers.get("Content-Type") != "application/json":
                return self.reply(403, {"error": "Refused"})
            try:
                args = json.loads(raw or b"{}")
                engine.command(self.path.rsplit("/", 1)[-1], args if isinstance(args, dict) else {})
            except ValueError:
                return self.reply(400, {"error": "Bad request"})
            except Refused as e:
                return self.reply(400, {"error": str(e)})
            self.reply(200, {})
    return Handler


def lan_ip():
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("192.0.2.1", 9))                # sends nothing, just picks the outgoing interface
        return s.getsockname()[0]
    except OSError:
        return "localhost"
    finally:
        s.close()


class Server(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = os.name != "nt"


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--sim", action="store_true", help="no hardware, a pretend servo board")
    ap.add_argument("--port", type=int, default=8088)
    args = ap.parse_args()

    stopping = threading.Event()
    engine = Engine(ROOT, args.sim)
    try:
        server = Server(("", args.port), make_handler(engine, stopping))
    except OSError as e:
        engine.close()
        raise SystemExit("Port %d is not available (%s). Try: python3 run.py --port %d"
                         % (args.port, e.strerror, args.port + 1))
    loop = threading.Thread(target=engine.run, args=(stopping,))
    loop.start()

    def quit_(*_):
        stopping.set()
        threading.Thread(target=server.shutdown).start()
    signal.signal(signal.SIGINT, quit_)
    signal.signal(signal.SIGTERM, quit_)
    if hasattr(signal, "SIGHUP"):                  # SSH window closed: still release the servos
        signal.signal(signal.SIGHUP, quit_)

    print("Leg control (%s)" % ("simulation" if args.sim else "real servos"))
    print("Open http://%s:%d on any device on your wifi. Ctrl+C releases the servos and quits." % (lan_ip(), args.port))
    if engine.fault:
        print("Servo board: " + engine.fault)
    try:
        server.serve_forever(poll_interval=0.2)
    finally:
        stopping.set()
        loop.join()
        engine.close()
        print("Servos released.")


if __name__ == "__main__":
    main()
