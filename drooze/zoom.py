"""Drive the Zoom desktop client as a participant: join, mute, speak device, chat, breakout rooms."""

import logging
import os
import functools
import subprocess
import threading
import time

import ApplicationServices as AS

from . import ax

MIC = "BlackHole 2ch"  # speech is played into this device, and Zoom listens to it
# Zoom's speaker: any device but MIC or one that includes it (the system's Multi-Output Device would feed the call
# back into MIC). Her ears take Zoom's sound from the app, not the device, so a device nobody hears works too.
SPEAKER = "MacBook Pro Speakers"  # ZOOM_SPEAKER in .env overrides it


def pid():
    return ax.pid_of("zoom.us")


DRIVING = threading.RLock()  # clicks and typing of one task at a time: speaking and chat run in different threads


def one_at_a_time(f):
    @functools.wraps(f)
    def run(*args, **kwargs):
        with DRIVING:
            return f(*args, **kwargs)
    return run


def menu(bar_item, item):
    """Click an item of Zoom's menu bar; False if it is not there or not enabled."""
    script = (
        'tell application "System Events" to tell process "zoom.us" to '
        f'click menu item "{item}" of menu 1 of menu bar item "{bar_item}" of menu bar 1'
    )
    return subprocess.run(["osascript", "-e", script], capture_output=True).returncode == 0


def meeting_window():
    for window in ax.windows(pid()):
        title = ax.label(window)
        if "Zoom Meeting" in title or "Breakout" in title or title.startswith("Zoom Webinar"):
            return window
    return None


def join(host, meeting_id, name, passcode=None):
    """Open the meeting in the desktop client under the given display name."""
    from urllib.parse import quote

    url = f"zoommtg://{host}/join?action=join&confno={meeting_id}&uname={quote(name)}"
    if passcode:
        url += f"&pwd={passcode}"
    subprocess.run(["open", url], check=True)


def activate():
    """Bring Zoom to the front: clicks and keystrokes go to whichever app is there."""
    subprocess.run(["osascript", "-e", 'tell application "zoom.us" to activate'], capture_output=True)
    time.sleep(0.4)


def click_at(element, dx=60):
    """Click a control that has no press action, such as an entry of Zoom's own menus."""
    activate()
    _, point = AS.AXValueGetValue(ax.attr(element, "AXPosition"), AS.kAXValueCGPointType, None)
    _, size = AS.AXValueGetValue(ax.attr(element, "AXSize"), AS.kAXValueCGSizeType, None)
    x, y = int(point.x + min(dx, size.width / 2)), int(point.y + size.height / 2)
    # Zoom's menus ignore a click that is not preceded by the pointer arriving
    subprocess.run(["cliclick", f"m:{x},{y}", "w:300", f"c:{x},{y}"], check=True)


def popup_entries():
    """(label, element) of the entries of the Zoom menu that is open now."""
    for window in ax.windows(pid()):
        if ax.label(window) == "Menu window":
            return [
                (ax.label(e), e)
                for _, e in ax.walk(window)
                if ax.attr(e, "AXRole") == "AXUnknown" and ax.label(e)
            ]
    return []


def set_audio_devices(mic=MIC, speaker=None):
    """Point Zoom's microphone and speaker at the given devices, from the Audio options menu."""
    speaker = speaker or os.environ.get("ZOOM_SPEAKER") or SPEAKER
    for section, device in (("Select a microphone", mic), ("Select a speaker", speaker)):
        button = ax.find(pid(), "Audio options", role="AXButton")
        if not button:
            return False
        activate()
        ax.press(button[0])
        time.sleep(2)
        entries = popup_entries()
        labels = [text for text, _ in entries]
        if section not in labels:
            subprocess.run(["cliclick", "kp:esc"])
            return False
        for text, element in entries[labels.index(section) + 1:]:
            if text == device:
                click_at(element)
                break
        time.sleep(1.5)
        subprocess.run(["cliclick", "kp:esc"])
        time.sleep(0.5)
    return True


def muted():
    """True or False from the toolbar's audio button; None if it cannot be told."""
    if ax.find(pid(), "Unmute my audio", role="AXButton"):
        return True
    if ax.find(pid(), "Mute my audio", role="AXButton"):
        return False
    return None


@one_at_a_time
def set_muted(want):
    """Mute or unmute, and check it took: Zoom 7 can ignore an accessibility press, so a real click follows."""
    for attempt in range(3):
        if muted() is want:
            return True
        name = "Unmute my audio" if muted() else "Mute my audio"
        buttons = ax.find(pid(), name, role="AXButton")
        if not buttons:
            time.sleep(1)
            continue
        if attempt == 0:
            ax.press(buttons[0])
        else:
            activate()
            click_at(buttons[0])
        time.sleep(1)
    return muted() is want


def in_breakout():
    window = meeting_window()
    return bool(window and "Breakout" in ax.label(window)) or bool(ax.find(pid(), "Leave room", role="AXButton"))


def pass_preview():
    """Get through the video preview Zoom may show before a meeting: mute, then Join."""
    joins = [e for e in ax.find(pid(), "Join", role="AXButton") if ax.label(e) == "Join"]
    if not joins or not ax.find(pid(), "Video, turn", role="AXButton"):
        return False
    for button in ax.find(pid(), "Audio, turn off, currently unmuted", role="AXButton"):
        ax.press(button)
    for button in ax.find(pid(), "Video, turn off", role="AXButton"):
        ax.press(button)
    time.sleep(0.5)
    return ax.press(joins[0])


def accept_prompts():
    """Press Join on any dialog that asks to enter a breakout room or to join audio. Returns what it pressed."""
    pressed = []
    if pass_preview():
        pressed.append("preview join")
    for window in ax.windows(pid()):
        texts = [ax.label(e) for _, e in ax.walk(window, limit=8)]
        blob = " ".join(texts).lower()
        if "breakout" in blob or "join audio" in blob or "сессионн" in blob:
            for _, element in ax.walk(window, limit=8):
                if ax.attr(element, "AXRole") != "AXButton":
                    continue
                text = ax.label(element).split(" | ")[0].strip().lower()
                if text in ("join", "join breakout room", "join with computer audio", "join audio", "ok", "got it"):
                    if ax.press(element):
                        pressed.append(text)
    if pressed:
        logging.info("zoom: pressed %s", pressed)
    return pressed


def state():
    """Where the client is: 'out', 'waiting' (waiting room or connecting), 'main' or 'room'."""
    if pid() is None:
        return "out"
    if in_breakout():
        return "room"
    if ax.find(pid(), "my audio", role="AXButton") or ax.find(pid(), "Join audio", role="AXButton"):
        return "main"
    titles = [ax.label(w) for w in ax.windows(pid())]
    if any(t and t not in ("Zoom Workplace", "Login", "ZM_HUD_TOAST_WINDOW") for t in titles):
        return "waiting"
    return "out"


def leave():
    for name in ("Leave", "End"):
        for button in ax.find(pid(), name, role="AXButton"):
            if ax.label(button).startswith(name):
                ax.press(button)
                time.sleep(1.5)
                for confirm in ax.find(pid(), "Leave meeting", role="AXButton"):
                    ax.press(confirm)
                return True
    return False


def paste(text):
    """Type text into the focused field through the clipboard, which carries Cyrillic unchanged."""
    subprocess.run(["pbcopy"], input=text.encode(), check=True)
    subprocess.run(["cliclick", "kd:cmd", "t:v", "ku:cmd"], check=True)


def stop_video():
    for button in ax.find(pid(), "Stop video", role="AXButton"):
        return ax.press(button)
    return True


def host_name():
    """The display name of the meeting's host, read from the participants panel; None if it cannot be told."""
    if not ax.find(pid(), "Close participants panel", role="AXButton"):
        menu("View", "Show participants")
        time.sleep(2)
    for window in ax.windows(pid()):
        for _, element in ax.walk(window):
            text = ax.label(element)
            if "(Host" in text and "me)" not in text.split("(Host")[1][:12]:
                return text.split("(Host")[0].strip(" ,")
    return None


def chat_tab(prefix):
    """The tab of the chat panel whose label starts with prefix, such as a participant's name."""
    for element in ax.find(pid(), prefix):
        text = ax.label(element)
        if text.lower().startswith(prefix.lower()) and " of " in text:
            return element
    return None


@one_at_a_time
def chat(text, everyone=False, to=None):
    """Send a chat message to everyone, or privately to one participant (the host unless named)."""
    if not ax.find(pid(), "Close chat panel", role="AXButton"):
        menu("View", "Show chat")
        time.sleep(2)
    if everyone:
        to = "Everyone"
    else:
        to = to or host_name()
        if not to:
            logging.warning("zoom: no host to send the message to")
            return False
    tab = chat_tab(to)
    if tab:  # a conversation with them is already open
        click_at(tab)
        time.sleep(1)
    else:
        new = chat_tab("New chat")
        if not new:
            logging.warning("zoom: chat: no New chat tab")
            return False
        click_at(new)
        time.sleep(1.5)
        members = ax.find(pid(), "Members to add", role="AXTextArea")
        if not members:
            logging.warning("zoom: chat: no field for the recipient")
            return False
        AS.AXUIElementSetAttributeValue(members[0], "AXValue", to)
        time.sleep(2)
        # Return does not pick the suggestion (2026-12-13: the message sat unsent with no recipient): click it
        # only the suggestions are labelled cells; the participants list and the video tiles are not
        picks = [e for e in ax.find(pid(), to, role="AXCell") if ax.label(e).startswith(to)]
        if not picks:
            logging.warning("zoom: no chat recipient %r offered", to)
            return False
        click_at(picks[0])
        time.sleep(1.5)
    # the input is labelled "Type message here..." or "Message <name> ..."; earlier messages are text areas too
    box = [e for e in ax.find(pid(), role="AXTextArea") if ax.label(e).startswith(("Type message", "Message "))]
    if not box:
        logging.warning("zoom: chat: no message box")
        return False
    # written into the input and sent with its button, not typed: keystrokes go to whichever app is in front, and on
    # 2026-12-22 that was not always Zoom. This also replaces what a failed attempt left there.
    if AS.AXUIElementSetAttributeValue(box[-1], "AXValue", text) != 0:
        logging.warning("zoom: chat: the message box takes no text")
        return False
    time.sleep(0.6)
    send = [e for e in ax.find(pid(), "Send", role="AXButton") if ax.label(e).split(" | ")[0].strip() == "Send"]
    if not send:
        logging.warning("zoom: chat: no Send button")
        return False
    ax.press(send[0])  # may report failure though it sent: a first message turns the panel into a new conversation
    # sent once the input no longer holds it (its label carries what is typed) and the conversation shows it
    for _ in range(8):
        time.sleep(0.5)
        box = [e for e in ax.find(pid(), role="AXTextArea") if ax.label(e).startswith(("Type message", "Message "))]
        emptied, shown = bool(box) and text[:40] not in ax.label(box[-1]), bool(ax.find(pid(), text[:40]))
        if emptied and shown:
            break
    if not (emptied and shown):
        logging.warning("zoom: chat: not sent (input emptied %s, message shown %s)", emptied, shown)
    return emptied and shown
