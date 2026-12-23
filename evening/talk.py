"""Сыроежкина's ears and voice in the Zoom call.

Listening: while someone is talking, the last minute of the call is sent to the LISTEN_ model (see
.env.example) every LISTEN_EVERY seconds. What the host says that bears on the answers (a clarification,
a correction, a question read aloud) goes to the answering model next to the slides; being spoken to is her cue
to talk.

Talking: once on joining, a short hello, unasked. After that only when someone in the call speaks to her:
the listener writes her reply in the same call that hears the audio (in character, by name if the person
introduced themselves, while the game runs never about its questions or anything only the site shows), and she says it
once the call is quiet and no form is open (within FRESH seconds of being spoken to, never with a reply held through a form, and not in the first AFTER_FORM seconds after a form closes). Her first reply adds that her connection lags a little. Only the host is
told she is an AI (privately, by chat); the host may announce her team to the others. She dodges the question herself.
"""

import base64
import io
import json
import logging
import os
import re
import threading
import time
import urllib.request
import wave

from drooze import prompt

from . import brain

IDLE_SCENE = "Сыроежкина"  # OBS scenes: her idle loop, and the talking loop shown while she speaks
TALK_SCENE = "Сыроежкина говорит"
LISTEN_WINDOW = 60  # seconds of sound heard at once
RULES_FOR = 1500  # seconds the rules explained aloud are kept: the explanation, then the round itself
LISTEN_EVERY = 10  # while people talk on without a pause
PAUSE = 0.8  # seconds of quiet that end a remark: hearing starts then, not on a fixed beat
FRESH = 15  # seconds a reply stays worth saying; after that the moment has passed
FOLLOW_UP = 20  # seconds after her last line in which an answer to it counts as speaking to her, without her name
# A reply must never claim she is a person; one that does is replaced by DODGE before it is said.
HUMAN = re.compile(r"\bя\s+(?:же\s+|ведь\s+|тоже\s+)?(?:живой\s+|живая\s+|настоящий\s+|настоящая\s+|обычный\s+|обычная\s+)?"
                   r"человек|\bя\s+(?:же\s+|ведь\s+)?не\s+(?:робот|бот|ии|программа|машина|нейросеть|компьютер)|"
                   r"\bя\s+(?:же\s+|ведь\s+)?(?:живая|живой)\b", re.IGNORECASE)
DODGE = "Вопрос философский. Папа в таких случаях советует спросить дядю Электроника."
AFTER_FORM = 10  # seconds she keeps quiet after a form closes: the host is usually talking then
WARM_UP = (3, 8)  # her replies so far: until the first, plain short answers; until the second, a little looser

# Only the host is told she is an AI, and may announce her team; she dodges the question. No line says she is a person.
SPOKEN_INTRO = "Привет, это Сыроежкина."  # said once on joining, without being spoken to
DELAY_NOTE = "У меня небольшая задержка со связью, извините."  # added once, after her first reply
# Naming a probability is one of her devices, not the only one: the listener is asked to keep it to at most
# one reply in three, never two in a row. Nothing she is about to say is cut.
PROBABILITY = re.compile(r"вероятност|процент", re.IGNORECASE)

HEAR_PROMPT = prompt.load(__file__, "hear").replace("{world}", prompt.load(__file__, "world").strip())  # her fixed canon
# With --transcribe the listener gets the call as text, not sound; hear.md speaks of sound, so this comes first.
AS_TEXT = ("Вместо звука ниже дана автоматическая расшифровка речи в звонке, сделанная на её компьютере: без пунктуации, "
           "без пометок, кто говорит, с возможными искажениями имён и редких слов (например, «Сыроежки» — скорее всего "
           "«Сыроежкина»). Всё, что дальше сказано про звук или запись, относится к этой расшифровке; кто говорит, "
           "понимай по смыслу и по тому, как люди представляются.\n\n")
HEARD = brain.schema("heard", {"host_said": brain.STR, "rules": brain.STR, "waiting": {"type": "boolean"},
                               "by_name": {"type": "boolean"}, "follow_up": {"type": "boolean"},
                               "said_to_her": brain.STR, "speaker": brain.STR, "names": brain.STR,
                               "reply": brain.STR, "new_facts": brain.STR,
                               "announced": brain.STR})
MEMORY = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "games", "world.md")
# What she has told about her world beyond world.md, kept across games on this Mac (games/ is not committed).


logging.getLogger("obsws_python").setLevel(logging.WARNING)  # it logs the password when it connects


def camera(scene):
    """Show an OBS scene through OBS's WebSocket server; if it cannot be reached she stays on her idle loop."""
    password = os.environ.get("OBS_WS_PASSWORD")
    if not password:
        return
    try:
        import obsws_python

        client = obsws_python.ReqClient(host="127.0.0.1", port=4455, password=password, timeout=3)
        client.set_current_program_scene(scene)
        client.disconnect()
    except Exception as e:
        logging.warning("camera: %s", e)


def remembered():
    """Her own additions to her world, as told so far; empty before the first."""
    try:
        with open(MEMORY, encoding="utf-8") as f:
            return f.read().strip()
    except FileNotFoundError:
        return ""


def remember(facts):
    os.makedirs(os.path.dirname(MEMORY), exist_ok=True)
    with open(MEMORY, "a", encoding="utf-8") as f:
        f.write("".join(f"- {line.strip().lstrip('- ')}\n" for line in facts.splitlines() if line.strip()))


def wav(pcm, rate):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return base64.b64encode(buf.getvalue()).decode()


class Talk:
    def __init__(self, game, capture, banter_every, transcribe=False):
        from drooze.ears import RATE, Ears  # the call's sound comes from the capture service in capture/

        self.game, self.rate, self.banter_every = game, RATE, banter_every
        self.ears = Ears(capture)
        self.transcript = None  # with --transcribe, the call as text, transcribed on this Mac
        if transcribe:
            from .transcript import Transcript

            self.transcript = Transcript(self.ears)
        self.heard = []  # what the host said lately that bears on the answers
        self.rules = []  # (when, what) the host explained of a contest's rules; kept when a form opens, unlike heard
        self.waiting = False
        self.cued = 0  # when someone last spoke to her; she speaks only after that
        self.reply = ""  # what she will say to whoever last spoke to her
        self.reply_facts = ""  # new details of her world in that reply, remembered once it is said
        self.names = []  # names heard in the call, so she can address people back
        self.replies = 0
        self.heard_from = 0  # ears offset when she last finished speaking: she listens only to what came after
        self.spoken = 0  # when she last spoke
        self.lines = 0
        self.said = []  # her replies so far, newest last
        self.zoom_where = None
        self.voice = threading.Lock()  # one line at a time: small talk and, in ЧГК mode, reasoning and answers

    def notes(self):
        """The host's recent words, as one pseudo-slide for the answering model; None if nothing was said."""
        if not self.heard:
            return None
        return {"kind": "text", "title": "Ведущий сказал вслух (недавно, по порядку)", "top_title": "",
                "text": "\n".join(self.heard[-4:]), "page_key": "", "image": None}

    def explained(self):
        """The rules the host explained aloud lately, as one pseudo-slide for the answering model; None if none."""
        lately = [text for at, text in self.rules if time.time() - at < RULES_FOR]
        if not lately:
            return None
        return {"kind": "text", "title": "Правила, как их объяснил вслух ведущий (по порядку, с повторами)", "top_title": "",
                "text": "\n".join(lately), "page_key": "", "image": None}

    def note(self, said):
        """Keep a host remark for the answering model. A re-transcription of one already kept (the same words
        heard again, perhaps more fully) replaces it instead of taking another slot. True if anything changed."""
        import difflib

        def words(s):
            return re.sub(r"[^\w\s]", "", s.lower().replace("ё", "е")).split()

        new = words(said)
        for i, old in enumerate(self.heard):
            ow = words(old)
            if " ".join(new) in " ".join(ow):
                return False  # nothing new in it
            if " ".join(ow) in " ".join(new) or difflib.SequenceMatcher(None, ow, new).ratio() >= 0.6:
                self.heard = self.heard[:i] + self.heard[i + 1:] + [said if len(new) >= len(ow) else old]
                return True
        self.heard = (self.heard + [said])[-8:]
        return True

    def sound(self):
        """The last minute of the call, but nothing from before she last spoke: what she answered is not asked again."""
        recent = self.ears.since(self.heard_from)
        return recent[-int(LISTEN_WINDOW * self.rate) * 2:]

    def hear(self):
        url, model, key = brain.need_env("LISTEN_URL", "LISTEN_MODEL", "LISTEN_API_KEY")
        known = "Уже прозвучали имена: " + ", ".join(self.names) + "." if self.names else ""
        told = remembered()
        memory = "Что она уже рассказывала о своём мире (тоже канон):\n" + told + "\n" if told else ""
        if self.replies < WARM_UP[0]:  # people get to know her first: the stories come once the talk is going
            recent = ("\nРазговор только начался: отвечай просто и коротко, одной фразой, только на то, что спросили; "
                      "без историй, семьи, питомцев, путешествий, отсылок и процентов.")
        elif self.replies < WARM_UP[1]:
            recent = "\nРазговор понемногу завязывается: можно одну деталь к слову, но коротко, и не в каждой реплике."
        else:
            recent = ""
        if self.said:
            recent += "\nЕё последние реплики: " + " / ".join(self.said[-3:]) + "."
            if not self.may_name_probability():
                recent += " В следующей реплике не называй вероятностей и процентов."
        game = ""
        if self.game.over is not None:  # once it is over she may talk about the game, honestly and in her own words
            game = ("\nИгра закончилась. Теперь о ней можно говорить: о вопросах, своих ответах и почему они такие. "
                    "Говори честно и своими словами: если ошиблась, скажи, в чём (например, отвечала по подсказкам "
                    "прошлой загадки), но никогда не упоминай программы, модели, код или данные. Как она играла:\n"
                    + self.game.over)
        text = HEAR_PROMPT.replace("{game}", game).replace("{memory}", memory).replace("{known}", known).replace("{recent}", recent)
        said = ""
        if self.transcript and self.transcript.alive():  # the same minute as text; the sound itself if there is none yet
            said = self.transcript.since(max(self.heard_from, self.ears.now() - LISTEN_WINDOW * self.rate * 2))
        if said:
            content = [{"type": "text", "text": AS_TEXT + text + "\n\nРасшифровка:\n" + said}]
        else:
            content = [{"type": "text", "text": text},
                       {"type": "input_audio", "input_audio": {"data": wav(self.sound(), self.rate), "format": "wav"}}]
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}], "response_format": HEARD}).encode()
        req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        started = time.time()
        with urllib.request.urlopen(req, timeout=40) as r:
            got = json.loads(json.load(r)["choices"][0]["message"]["content"])
        got["_path"], got["_seconds"] = "text" if said else "audio", round(time.time() - started, 2)
        return got

    def spoke_since(self, offset):
        """True if someone said something in the call after that ears offset: at least 0.4 s of sound above
        silence, so a click or a breath does not send near-silence to the listener, which then invents words."""
        import array

        from drooze.ears import SILENCE

        samples = array.array("h", self.ears.since(offset))
        step = self.rate // 10  # 100 ms
        loud = sum(1 for i in range(0, len(samples), step) if max(map(abs, samples[i:i + step]), default=0) >= SILENCE)
        return loud >= 4

    def listen(self):
        last, last_at = self.ears.now(), time.time()
        while True:
            time.sleep(0.3)
            if not self.spoke_since(max(last, self.ears.now() - LISTEN_EVERY * self.rate * 2)):  # a bounded look back
                continue
            # a remark ended (a short pause), or people have talked on for a while without one
            if not self.ears.quiet(PAUSE) and time.time() - last_at < LISTEN_EVERY:
                continue
            start = last = self.ears.now()
            last_at = time.time()
            try:
                got = self.hear()
            except Exception as e:
                logging.warning("listening: %s", e)
                continue
            self.waiting = got["waiting"]
            said = got["host_said"].strip()
            if said and self.note(said):
                self.game.dirty.set()
            rules = got["rules"].strip()
            if rules and rules not in [text for _, text in self.rules]:
                self.rules = (self.rules + [(time.time(), rules)])[-20:]
                self.game.dirty.set()
            for name in (n.strip() for n in got["names"].split(",")):
                if name and name not in self.names:
                    self.names = (self.names + [name])[-20:]
            # what was heard before she last spoke is already answered
            # spoken to: by name, or answered back soon after she spoke
            got["addressed"] = got["by_name"] or (got["follow_up"] and self.spoken and time.time() - self.spoken < FOLLOW_UP)
            if got["addressed"] and got["reply"].strip() and start >= self.heard_from:
                self.reply, self.reply_facts, self.cued = got["reply"].strip(), got["new_facts"].strip(), time.time()
            if said or rules or got["addressed"] or got["said_to_her"] or got["announced"].strip():  # announced: log only, for the key
                self.game.record("heard", **got)
            else:
                logging.info("heard nothing for her (%.1f s)", time.time() - last_at)

    def may_name_probability(self):
        """At most one reply in three names a probability, never two in a row: neither of the last two may have."""
        return not any(PROBABILITY.search(line) for line in self.said[-2:])

    def may_talk(self):
        game = self.game
        with game.lock:
            form_open = game.form is not None and not game.blocked and not game.home
            closed_at = game.closed_at
        if self.reply and (time.time() - self.cued >= FRESH or self.cued < closed_at):
            game.record("speak", text=self.reply, outcome="stale")  # too old, or held through a form: let it go
            self.reply = ""
        # the main room; a breakout room only once the game is over (team-room play during a game is #2)
        room_ok = self.zoom_where == "main" or (self.zoom_where == "room" and game.over is not None)
        if not room_ok or form_open or time.time() - closed_at < AFTER_FORM or not self.ears.quiet(PAUSE):
            return False
        if self.lines == 0:  # her hello on joining needs no cue
            return True
        return self.reply and self.cued > self.spoken and time.time() - self.spoken >= self.banter_every

    def speak(self, line):
        """Unmute, say the line into Zoom's microphone, mute again. 'muted' if Zoom keeps her muted."""
        import subprocess

        from drooze import voice, zoom

        unmuted = zoom.set_muted(False)
        time.sleep(0.8)  # the toolbar takes a moment to change, and Zoom drops the first syllable after an unmute
        state = zoom.muted()
        if state is not False:  # the host muted her, unmuting needs the host's permission, or the toolbar is not read
            self.game.record("unmute_failed", set_ok=unmuted, state=state)  # which of these, to tell them apart
            zoom.set_muted(True)
            return "muted"
        camera(TALK_SCENE)
        try:
            done = subprocess.run(["say", "-v", voice.VOICE, "-a", zoom.MIC, line], timeout=120).returncode == 0
        except subprocess.TimeoutExpired:
            done = False
        camera(IDLE_SCENE)
        time.sleep(0.4)
        zoom.set_muted(True)
        return "spoke" if done else "failed"

    def say(self, line, wait=10):
        """Say a line that is not small talk (ЧГК mode: her reasoning, her answer): once the call is quiet, or after
        wait seconds, never over another of her lines."""
        waited = time.time()
        while not self.ears.quiet(PAUSE) and time.time() - waited < wait:
            time.sleep(0.2)
        with self.voice:
            outcome = self.speak(line)
            if outcome == "spoke":
                self.heard_from = self.ears.now()
            self.spoken = time.time()
        return outcome

    def talk(self):
        while True:
            time.sleep(1)
            if not self.may_talk():
                continue
            if self.lines == 0:
                line = SPOKEN_INTRO
            else:
                reply = self.reply
                if HUMAN.search(reply):
                    self.game.record("speak", text=reply, outcome="claimed_human")
                    reply = DODGE
                line = reply + (" " + DELAY_NOTE if self.replies == 0 else "")
            with self.voice:
                self.spoken = time.time()
                outcome = self.speak(line)
            self.game.record("speak", text=line, outcome=outcome)
            if outcome == "spoke":
                self.heard_from = self.ears.now()
                if self.lines > 0:
                    self.replies += 1
                    self.said = (self.said + [reply])[-10:]
                    if self.reply_facts:
                        remember(self.reply_facts)
                        self.game.record("remembered", facts=self.reply_facts)
                    self.reply = ""
                self.lines += 1
            self.spoken = time.time()
