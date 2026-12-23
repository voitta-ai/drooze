"""The game site evening-zoom.club: its socket.io feed, the slides it shows, and the team's answer forms.

Everything here is what a team's own browser does on that site: it announces itself, receives the
page, form, timer and block events the server pushes to every team, loads the slide the server says is
showing, and saves the team's answers through POST /answer. It never asks for a slide the server has
not pushed, and never sends any team_id but the one the login returned.
"""

import json
import logging
import threading
import time
from concurrent.futures import ThreadPoolExecutor

import requests
import socketio

BASE = "https://evening-zoom.club"
UA = {"User-Agent": "Mozilla/5.0 (Macintosh) drooze-evening"}


class Site:
    def __init__(self, on_event, base=BASE):
        self.base = base.rstrip("/")
        self.http = requests.Session()
        self.http.headers.update(UA)
        self.on_event = on_event  # called with each "game" message, from the socket's thread
        self.team_id, self.team_name = 0, ""
        self.config = {}
        self.lock = threading.Lock()
        self.sio = socketio.Client(reconnection=True, reconnection_delay_max=10)
        self.sio.on("connect", self._connected)
        self.sio.on("disconnect", lambda *a: logging.warning("site: disconnected %s", a))
        self.sio.on("game", self._game)
        self.sio.on("inactivity_kick", self._kicked)

    # -- the feed ----------------------------------------------------------------------------------

    def connect(self):
        """Connect, retrying: a refused first connection is not a reason to miss the game."""
        for attempt in range(1, 31):
            try:
                self.load_config()
                self.sio.connect(self.base, transports=["websocket"], headers=UA, wait_timeout=15)
                return
            except Exception as e:
                logging.warning("site: connect attempt %d: %s", attempt, e)
                time.sleep(min(30, 2 * attempt))
        raise SystemExit("could not connect to the game site")

    def _connected(self):
        logging.info("site: connected")
        self.presence()

    def presence(self):
        self.sio.emit("presence", {"role": "user", "team_id": self.team_id, "team_name": self.team_name})

    def _kicked(self, *a):
        # the browser gives up here; the agent lets keep_connected() bring it back, which the server serves like a reload
        logging.warning("site: kicked for inactivity; reconnecting")

    def keep_connected(self):
        """Run for good: whenever the connection is down, connect again. The agent lives as long as this does."""
        while True:
            time.sleep(5)
            if self.sio.connected:
                continue
            try:
                self.sio.disconnect()
            except Exception:
                pass
            try:
                self.sio.connect(self.base, transports=["websocket"], headers=UA, wait_timeout=15)
                logging.info("site: reconnected")
            except Exception as e:
                logging.warning("site: reconnect: %s", e)

    def _game(self, msg, *_):  # the server adds an event id after the message (seen since 2026-12-22)
        if isinstance(msg, str):
            msg = json.loads(msg)
        if msg.get("type") == "start_game":
            self.load_config()
        try:
            self.on_event(msg)
        except Exception:
            logging.exception("site: handling %s", msg.get("type"))

    def load_config(self):
        """The game's settings (/map): round labels, timers, and the scoring the forms are judged by."""
        rows = self.http.get(self.base + "/map", timeout=15).json()
        self.config = {row["key"]: row["value"] for row in rows}

    # -- slides ------------------------------------------------------------------------------------

    def slide(self, page, page_key):
        """The slide the server pushed: {"kind", "text", "title", "top_title", "page_key", "image"}."""
        body = {"page": page, "pageKey": page_key or "", "pairImage": ""}
        meta = self.http.post(self.base + "/page-ldr", json=body, timeout=15).json() or {}
        out = {
            "kind": meta.get("kind") or "image", "text": meta.get("text") or "", "title": meta.get("title") or "",
            "top_title": meta.get("topTitle") or "", "page_key": page_key or "", "image": None,
        }
        if out["kind"] != "text":
            r = self.http.post(self.base + "/img-ldr", json=body, timeout=20)
            if r.ok and r.content:
                out["image"] = (r.headers.get("Content-Type") or "image/jpeg", r.content)
        return out

    def echo_tiles(self):
        """Эхо: its task (tile 0) and pictures 1-15 as [(page, key, slide)], the way the site's own page loads them.
        Call it only once the server has pushed the echo page."""
        self.load_config()
        try:
            status = self.http.get(self.base + "/echo-img-status", timeout=15).json()
        except Exception as e:
            logging.warning("site: echo-img-status: %s", e)
            status = {}
        slots = {int(n) for n in status.get("slots") or []}

        def tile(n):
            key = f"EC{n}"
            page = self.config.get(key) or self.config.get("game." + key)
            slide = {"kind": "image", "text": "", "top_title": "Эхо", "page_key": key, "image": None}
            for attempt in range(2):
                try:
                    if page:
                        got = self.slide(page, key)
                        # a picture's own text is not shown to the teams in this round, so she does not get it either
                        slide.update(kind=got["kind"], image=got["image"], text=got["text"] if got["kind"] == "text" else "")
                    if not slide["image"] and not slide["text"] and n in slots:
                        r = self.http.get(f"{self.base}/echo-img/{n}", params={"v": status.get("version") or 0}, timeout=20)
                        r.raise_for_status()
                        slide["image"] = (r.headers.get("Content-Type") or "image/jpeg", r.content)
                    break
                except Exception as e:
                    logging.warning("site: echo tile %d: %s", n, e)
            slide["title"] = "Задание" if n == 0 else f"Картинка {n}"
            return (page or f"echo-{n}", key, slide) if slide["image"] or slide["text"] else None

        with ThreadPoolExecutor(4) as pool:
            return [t for t in pool.map(tile, range(16)) if t]

    # -- the team ----------------------------------------------------------------------------------

    # The only requests the agent may send to /answer: login, and the team's own answer forms. Nothing else
    # the site accepts there (password changes, anything an organizer's screen sends) can leave this process.
    ALLOWED = {"login", "entry", "choice1", "choice2", "wager", "auction", "pair_set", "echo_get", "echo_set"}

    def send(self, body):
        """POST /answer, if it is one of the team's own requests; the reply as the site gives it."""
        if body.get("name") not in self.ALLOWED:
            raise PermissionError(f"refused: /answer request {body.get('name')!r} is not one of the team's forms")
        if body.get("name") != "login" and (not self.team_id or body.get("team_id") != self.team_id):
            raise PermissionError("refused: a form may only be sent for this team, once logged in")
        r = self.http.post(self.base + "/answer", json=body, timeout=15)
        r.raise_for_status()
        return r.json()

    def post(self, body):
        """send(), for the forms whose reply is a list with #SUCCESS# or #ERROR# first."""
        reply = self.send(body)
        if not isinstance(reply, list):
            return ["#ERROR#", str(reply)]
        if reply and reply[0] not in ("#SUCCESS#", "#ERROR#"):
            reply = ["#ERROR#", str(reply[0])]
        return reply

    def login(self, user, password):
        """Log in as the team; returns an error text, or None on success."""
        reply = self.post({"name": "login", "user": user, "password": password})
        if reply[0] != "#SUCCESS#":
            return reply[1] if len(reply) > 1 else "login refused"
        if len(reply) > 3 and reply[3] == 1:
            return "the site requires this team's password to be changed first: do it in a browser"
        self.team_id, self.team_name = reply[1], reply[2]
        self.presence()
        return None

    def save(self, body):
        """Save one of the team's forms: body without team_id and save, which are added here."""
        return self.post({**body, "team_id": self.team_id, "save": 1})

    def read(self, body):
        """Read back what the site holds for one of the team's forms."""
        return self.post({**body, "team_id": self.team_id, "read": 1})

    def echo_save(self, answers):
        """Save all fifteen Эхо answers; replies in the shape of post()."""
        reply = self.send({"name": "echo_set", "team_id": self.team_id, "answers": answers})
        ok = isinstance(reply, list) and reply and isinstance(reply[0], dict) and reply[0].get("status") == "ok"
        return ["#SUCCESS#"] if ok else ["#ERROR#", str(reply)[:300]]

    def echo_read(self):
        """The Эхо answers the site holds for the team: fifteen texts, or None."""
        reply = self.send({"name": "echo_get", "team_id": self.team_id})
        held = reply[0].get("answers") if isinstance(reply, list) and reply and isinstance(reply[0], dict) else None
        return held if isinstance(held, list) else None
