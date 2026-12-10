"""Video of the talk before and after a game: the Zoom meeting window, with the call's sound.

ffmpeg records the screen cropped to Zoom's meeting window and, as its sound, the capture service's
/audio stream (what the call sounds like, her voice included). Fragmented MP4, so a file cut short by
Ctrl-C still plays. Only with --record, and only after the host has agreed: other players are in it.
"""

import logging
import os
import subprocess
import time

import AppKit

SCRIPT = '''tell application "System Events" to tell process "zoom.us"
    set out to ""
    repeat with w in windows
        set {x, y} to position of w
        set {cx, cy} to size of w
        set out to out & name of w & tab & x & tab & y & tab & cx & tab & cy & linefeed
    end repeat
    return out
end tell'''


def meeting_window():
    """(x, y, width, height) of Zoom's meeting window in screen pixels, or None if it cannot be found."""
    try:
        out = subprocess.run(["osascript", "-e", SCRIPT], capture_output=True, text=True, timeout=10).stdout
    except subprocess.TimeoutExpired:
        return None
    windows = []
    for line in out.splitlines():
        parts = line.split("\t")
        if len(parts) == 5 and all(p.strip().lstrip("-").isdigit() for p in parts[1:]):
            windows.append((parts[0], *(int(p) for p in parts[1:])))
    meeting = [w for w in windows if "meeting" in w[0].lower()] or sorted(windows, key=lambda w: -w[3] * w[4])[:1]
    if not meeting:
        return None
    scale = AppKit.NSScreen.mainScreen().backingScaleFactor()
    _, x, y, w, h = meeting[0]
    even = lambda v: int(v * scale) // 2 * 2  # the encoder wants even sizes
    return even(max(x, 0)), even(max(y, 0)), even(w), even(h)


class Recorder:
    def __init__(self, day, capture):
        self.dir, self.audio = os.path.join(day, "video"), capture.rstrip("/") + "/audio"
        self.proc, self.name = None, None

    def start(self, name):
        """Start recording into video/<name>-<time>.mp4; returns the file, or None if it could not start."""
        if self.proc:
            return None
        box = meeting_window()
        if not box:
            logging.warning("record: no Zoom meeting window to record")
            return None
        x, y, w, h = box
        os.makedirs(self.dir, exist_ok=True)
        path = os.path.join(self.dir, f"{name}-{time.strftime('%H%M%S')}.mp4")
        cmd = ["ffmpeg", "-hide_banner", "-loglevel", "error", "-y",
               "-f", "avfoundation", "-pixel_format", "nv12", "-capture_cursor", "0", "-framerate", "15", "-i", "Capture screen 0:none",
               "-f", "s16le", "-ar", "16000", "-ac", "1", "-i", self.audio,
               "-vf", f"crop={w}:{h}:{x}:{y}", "-c:v", "h264_videotoolbox", "-b:v", "3M", "-c:a", "aac",
               "-movflags", "frag_keyframe+empty_moov", path]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE)
        self.name = path
        return path

    def stop(self):
        """Stop the recording if one is running; returns its file."""
        if not self.proc:
            return None
        try:
            self.proc.communicate(b"q", timeout=10)  # ffmpeg's own clean stop
        except (subprocess.TimeoutExpired, OSError):
            self.proc.kill()
        path, self.proc, self.name = self.name, None, None
        return path
