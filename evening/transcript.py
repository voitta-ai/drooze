"""The call as text, transcribed on this Mac as it is heard (--transcribe): capture/transcribe.swift, macOS 26's
DictationTranscriber, fed every chunk the ears hear. The listener then sends a short text instead of a minute of
sound. Nothing leaves the Mac for the transcription itself.

Building the helper needs the macOS 26 SDK: Command Line Tools for Xcode 26 (or Xcode 26). DEVELOPER_DIR picks
the tools if set; otherwise the Command Line Tools are used when they have it.
"""

import glob
import json
import logging
import os
import queue
import subprocess
import threading

from drooze.ears import RATE

CAPTURE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "capture")
SOURCE = os.path.join(CAPTURE, "transcribe.swift")
BINARY = os.path.join(CAPTURE, "transcribe")
CLT = "/Library/Developer/CommandLineTools"


def build():
    """Build the helper if it is missing or older than its source. True if it is there."""
    if os.path.exists(BINARY) and os.path.getmtime(BINARY) >= os.path.getmtime(SOURCE):
        return True
    env = dict(os.environ)
    if "DEVELOPER_DIR" not in env and glob.glob(os.path.join(CLT, "SDKs", "MacOSX26*.sdk")):
        env["DEVELOPER_DIR"] = CLT
    done = subprocess.run(["xcrun", "swiftc", "-parse-as-library", "-O", "-o", BINARY, SOURCE], env=env,
                          capture_output=True, text=True)
    if done.returncode:
        logging.warning("transcribe: could not build %s (needs the macOS 26 SDK): %s", SOURCE, done.stderr[-500:])
    return done.returncode == 0


class Transcript:
    def __init__(self, ears):
        self.base = None  # ears offset of the first chunk the helper got: its second 0
        self.finals = []  # (start, end, text), seconds since base
        self.volatile = None  # the latest result still being revised, over the stretch after the finals
        self.lock = threading.Lock()
        self.proc = None
        if not build():
            return
        self.proc = subprocess.Popen([BINARY, "ru-RU"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=False)
        self.queue = queue.Queue(maxsize=100)  # chunks of 0.2 s: 20 s of sound
        threading.Thread(target=self._write, daemon=True).start()
        threading.Thread(target=self._read, daemon=True).start()
        threading.Thread(target=self._errors, daemon=True).start()
        ears.taps.append(self.feed)

    def alive(self):
        return self.proc is not None and self.proc.poll() is None

    def feed(self, chunk, offset):
        """Called by the ears for every chunk: queued, never blocking them. If the helper falls behind by more than
        the queue holds, it is stopped rather than fed with a gap (its times would no longer match the sound), and
        the listener goes back to sending sound."""
        if not self.alive():
            return
        if self.base is None:
            self.base = offset
        try:
            self.queue.put_nowait(chunk)
        except queue.Full:
            logging.warning("transcribe: the helper fell behind; back to sending sound")
            self.proc.kill()

    def _write(self):
        while self.alive():
            chunk = self.queue.get()
            try:
                self.proc.stdin.write(chunk)
                self.proc.stdin.flush()
            except OSError as e:
                logging.warning("transcribe: the helper stopped taking sound: %s", e)
                self.proc.kill()

    def _read(self):
        for line in self.proc.stdout:
            try:
                r = json.loads(line)
            except ValueError:
                continue
            with self.lock:
                if r["final"]:
                    self.finals = (self.finals + [(r["start"], r["end"], r["text"])])[-200:]
                    if self.volatile and self.volatile[0] < r["end"]:
                        self.volatile = None
                else:
                    self.volatile = (r["start"], r["end"], r["text"])
        logging.warning("transcribe: the helper exited (%s)", self.proc.poll())

    def _errors(self):
        for line in self.proc.stderr:
            logging.info("%s", line.decode(errors="replace").strip())

    def since(self, offset):
        """What was said from that ears offset on, as text: the results that end after it, in order."""
        if self.base is None:
            return ""
        t = (offset - self.base) / (RATE * 2)
        with self.lock:
            parts = [text for start, end, text in self.finals if end > t]
            if self.volatile and self.volatile[1] > t:
                parts.append(self.volatile[2])
        return " ".join(p.strip() for p in parts if p.strip())
