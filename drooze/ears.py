"""Hear and see the call through the capture service in capture/ (system audio and the screen, over HTTP)."""

import array
import logging
import threading
import time
import urllib.request

RATE = 16000  # the capture's /audio: 16 kHz mono signed 16-bit little-endian PCM
KEEP = 300  # seconds of sound kept
SILENCE = 300  # loudest sample of a stretch with nothing said in it


class Ears:
    def __init__(self, base):
        self.base = base.rstrip("/")
        self.sound = bytearray()
        self.lock = threading.Lock()
        self.total = 0  # bytes heard since the start, so a moment can be named by its offset
        self.taps = []  # callables given every chunk as it is heard, with its offset (evening's on-device transcription)
        threading.Thread(target=self._hear, daemon=True).start()

    def _hear(self):
        while True:
            try:
                with urllib.request.urlopen(self.base + "/audio", timeout=10) as r:
                    while chunk := r.read(6400):
                        chunk = chunk[:len(chunk) // 2 * 2]  # whole samples
                        with self.lock:
                            offset = self.total
                            self.sound.extend(chunk)
                            self.total += len(chunk)
                            del self.sound[:max(0, len(self.sound) - KEEP * RATE * 2)]
                        for tap in self.taps:
                            tap(chunk, offset)
            except OSError as e:
                logging.warning("hearing %s: %s", self.base, e)
            time.sleep(1)

    def now(self):
        with self.lock:
            return self.total

    def last(self, seconds):
        with self.lock:
            return bytes(self.sound[-int(seconds * RATE) * 2:])

    def since(self, offset):
        """The sound from a moment named by now() up to the present, as far back as is kept."""
        with self.lock:
            back = min(self.total - offset, len(self.sound))
            return bytes(self.sound[len(self.sound) - back:]) if back > 0 else b""

    def quiet(self, seconds):
        """True if nothing was said in the last stretch of that length."""
        samples = array.array("h", self.last(seconds))
        return not samples or max(max(samples), -min(samples)) < SILENCE

    def frame(self):
        try:
            with urllib.request.urlopen(self.base + "/frame.jpg", timeout=5) as r:
                return r.read()
        except OSError as e:
            logging.warning("seeing %s: %s", self.base, e)
            return None
