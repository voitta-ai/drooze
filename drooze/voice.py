"""Speak into the call: synthesized speech is played into the device Zoom uses as its microphone."""

import logging
import subprocess
import time

from . import zoom

VOICE = "Milena"  # the only Russian voice installed on macOS


def say(text, voice=VOICE, device=zoom.MIC):
    """Unmute, speak, mute again. Returns False if the speech could not be played."""
    logging.info("speaking: %s", text)
    zoom.set_muted(False)
    time.sleep(0.6)  # Zoom drops the first syllable right after an unmute
    try:
        done = subprocess.run(["say", "-v", voice, "-a", device, text], timeout=120).returncode == 0
    except subprocess.TimeoutExpired:
        done = False
    time.sleep(0.4)
    zoom.set_muted(True)
    return done
