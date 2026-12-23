"""Read and press controls of another macOS app through the Accessibility API.

Zoom has no participant-side API, so the agent drives the desktop client the
way a screen reader would. Needs the Accessibility permission for the process
that launches Python.
"""

import subprocess
import sys

import ApplicationServices as AS

TEXT_ATTRS = ("AXTitle", "AXDescription", "AXValue", "AXHelp")


def pid_of(process="zoom.us"):
    out = subprocess.run(["pgrep", "-x", process], capture_output=True, text=True).stdout.split()
    return int(out[0]) if out else None


def attr(element, name):
    err, value = AS.AXUIElementCopyAttributeValue(element, name, None)
    return value if err == 0 else None


def label(element):
    """The texts a control is known by, joined; empty when it has none."""
    parts = []
    for name in TEXT_ATTRS:
        value = attr(element, name)
        if isinstance(value, str) and value and value not in parts:
            parts.append(value)
    return " | ".join(parts)


def walk(element, depth=0, limit=40):
    """Yield (depth, element) for the element and everything under it.

    Zoom's toolbar buttons report themselves as their own only child, without
    end, so a child that repeats its parent's role and label is not followed.
    """
    yield depth, element
    if depth >= limit:
        return
    me = (attr(element, "AXRole"), label(element))
    for child in attr(element, "AXChildren") or []:
        if me[1] and (attr(child, "AXRole"), label(child)) == me:
            continue
        yield from walk(child, depth + 1, limit)


def windows(pid):
    if pid is None:  # the app is not running, or still opening
        return []
    return attr(AS.AXUIElementCreateApplication(pid), "AXWindows") or []


def find(pid, *needles, role=None):
    """Controls whose label contains every needle, case-insensitively."""
    needles = [n.lower() for n in needles]
    found = []
    for window in windows(pid):
        for _, element in walk(window):
            if role and attr(element, "AXRole") != role:
                continue
            text = label(element).lower()
            if text and all(n in text for n in needles):
                found.append(element)
    return found


def press(element):
    return AS.AXUIElementPerformAction(element, "AXPress") == 0


def dump(pid, out=sys.stdout):
    for window in windows(pid):
        for depth, element in walk(window):
            text = label(element)
            role = attr(element, "AXRole") or "?"
            if text or depth == 0:
                print(f"{'  ' * depth}{role}: {text}", file=out)


if __name__ == "__main__":
    pid = pid_of(sys.argv[1] if len(sys.argv) > 1 else "zoom.us")
    if pid is None:
        sys.exit("process is not running")
    dump(pid)
