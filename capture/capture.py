#!/usr/bin/env python3
"""Capture the macOS screen periodically and stream it locally as MJPEG.

Uses the built-in `screencapture` tool, so no third-party dependencies.
The terminal running this needs Screen Recording permission
(System Settings > Privacy & Security > Screen Recording).
The system audio comes from sysaudio next to this script, built from
sysaudio.swift by capturectl; without it /audio is off.

Endpoints:
  /           HTML page showing the live stream
  /stream     multipart/x-mixed-replace MJPEG stream
  /frame.jpg  latest single frame
  /audio      system audio as it plays: 16 kHz mono signed 16-bit little-endian PCM
"""

import argparse
import os
import queue
import socket
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

BOUNDARY = "frame"

latest = {"jpeg": None, "seq": 0}
cond = threading.Condition()

SYSAUDIO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "sysaudio")
AUDIO_CHUNK = 6400  # bytes, 0.2 s; even, so every chunk holds whole samples
audio_on = False
listeners = set()  # a queue of chunks per /audio client
listeners_lock = threading.Lock()


def local_ip():
    """Return the address of the interface that carries the default route.

    Connecting a UDP socket sends no packets; it only makes the kernel pick
    the outgoing interface, whose address we then read back.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 80))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def capture_loop(interval, display, cursor):
    fd, path = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    cmd = ["screencapture", "-x", "-t", "jpg"]
    if display:
        cmd += ["-D", str(display)]
    if cursor:
        cmd.append("-C")
    cmd.append(path)
    try:
        while True:
            started = time.monotonic()
            result = subprocess.run(cmd, capture_output=True)
            if result.returncode == 0:
                with open(path, "rb") as f:
                    data = f.read()
                if data:
                    with cond:
                        latest["jpeg"] = data
                        latest["seq"] += 1
                        cond.notify_all()
            else:
                print("screencapture failed:", result.stderr.decode().strip(), flush=True)
            time.sleep(max(0.0, interval - (time.monotonic() - started)))
    finally:
        os.unlink(path)


def audio_loop():
    """Run sysaudio and pass its sound to every /audio client, restarting it whenever it exits."""
    while True:
        proc = subprocess.Popen([SYSAUDIO], stdout=subprocess.PIPE)  # its errors go to the log
        while chunk := proc.stdout.read(AUDIO_CHUNK):
            with listeners_lock:
                for q in listeners:
                    try:
                        q.put_nowait(chunk)
                    except queue.Full:  # a client that stopped reading loses sound; the others do not
                        pass
        print(f"sysaudio exited with {proc.wait()}; restarting in 5 s", flush=True)
        time.sleep(5)


INDEX = b"""<!doctype html>
<html><head><title>capture</title>
<style>body{margin:0;background:#000}img{width:100vw;height:100vh;object-fit:contain}</style>
</head><body><img src="/stream"></body></html>
"""


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            self._send(200, "text/html", INDEX)
        elif self.path == "/frame.jpg":
            with cond:
                cond.wait_for(lambda: latest["jpeg"] is not None)
                data = latest["jpeg"]
            self._send(200, "image/jpeg", data)
        elif self.path == "/stream":
            self._stream()
        elif self.path == "/audio" and audio_on:
            self._audio()
        else:
            self._send(404, "text/plain", b"not found")

    def _send(self, code, ctype, body):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _stream(self):
        self.send_response(200)
        self.send_header("Content-Type", f"multipart/x-mixed-replace; boundary={BOUNDARY}")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        seen = 0
        try:
            while True:
                with cond:
                    cond.wait_for(lambda: latest["seq"] != seen)
                    seen = latest["seq"]
                    data = latest["jpeg"]
                self.wfile.write(
                    f"--{BOUNDARY}\r\nContent-Type: image/jpeg\r\n"
                    f"Content-Length: {len(data)}\r\n\r\n".encode()
                )
                self.wfile.write(data)
                self.wfile.write(b"\r\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass

    def _audio(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/octet-stream")
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        q = queue.Queue(maxsize=300)  # a minute of sound
        with listeners_lock:
            listeners.add(q)
        try:
            while True:
                self.wfile.write(q.get(timeout=10))
        except (queue.Empty, BrokenPipeError, ConnectionResetError):  # no sound for 10 s, or the client left
            pass
        finally:
            with listeners_lock:
                listeners.discard(q)

    def log_message(self, format, *args):
        pass


def main():
    global audio_on
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--host", default="127.0.0.1",
                   help="address to bind (default: %(default)s, this Mac only; 'lan' for the default-route interface)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--interval", type=float, default=1.0, help="seconds between captures")
    p.add_argument("--display", type=int, help="display number (1 = main)")
    p.add_argument("--cursor", action="store_true", help="include mouse cursor")
    p.add_argument("--check", action="store_true", help="validate arguments and test-bind the port, then exit")
    args = p.parse_args()
    if args.host == "lan":
        args.host = local_ip()

    try:
        server = ThreadingHTTPServer((args.host, args.port), Handler)
    except OSError as e:
        sys.exit(f"capture.py: cannot bind {args.host}:{args.port}: {e.strerror}")
    if args.check:
        server.server_close()
        print(f"http://{args.host}:{args.port}/")
        return
    server.daemon_threads = True
    threading.Thread(
        target=capture_loop, args=(args.interval, args.display, args.cursor), daemon=True
    ).start()
    audio_on = os.path.exists(SYSAUDIO)
    if audio_on:
        threading.Thread(target=audio_loop, daemon=True).start()
    else:
        print(f"no {SYSAUDIO}, so /audio is off", flush=True)
    print(f"Streaming on http://{args.host}:{args.port}/", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
