"""Сыроежкина's ears and voice in the Zoom call.

Listening: while someone is talking, the last minute of the call is sent to the LISTEN_ model (see
.env.example) every LISTEN_EVERY seconds. What the host says that bears on the answers (a clarification,
a correction, a question read aloud) goes to the answering model next to the slides; being spoken to is her cue
to talk.

Talking: once on joining, a short hello, unasked. After that only when someone in the call speaks to her:
the listener writes her reply in the same call that hears the audio (in character, by name if the person
introduced themselves, never about the current question or anything only the site shows), and she says it
once the call is quiet and no form is open. Her first reply adds that her connection lags a little. Only the host is
told she is an AI (privately, by chat); the other teams learn it at the end.
"""

import base64
import io
import json
import logging
import os
import time
import urllib.request
import wave

from . import brain

IDLE_SCENE = "Сыроежкина"  # OBS scenes: her idle loop, and the talking loop shown while she speaks
TALK_SCENE = "Сыроежкина говорит"
LISTEN_WINDOW = 60  # seconds of sound heard at once
LISTEN_EVERY = 10  # while people talk on without a pause
PAUSE = 0.8  # seconds of quiet that end a remark: hearing starts then, not on a fixed beat

# Only the host is told she is an AI; the others learn it at the end. No line says she is a person either.
SPOKEN_INTRO = "Привет, это Сыроежкина."  # said once on joining, without being spoken to
DELAY_NOTE = "У меня небольшая задержка со связью, извините."  # added once, after her first reply

HEAR_PROMPT = """Это звук Zoom-звонка русскоязычной интеллектуальной игры (квиз «Без дураков») с того момента,
как Сыроежкина последний раз говорила (не больше минуты). Ведущий показывает вопросы на сайте и иногда читает
или поясняет их вслух; команды ждут, болтают или думают.

Сыроежкина — участница звонка, играет одна, отдельной командой, в своей комнате, по приглашению Гриши; ответы
сдаёт через сайт игры, как все. Её зовут Милена Сергеевна Сыроежкина. Она школьница-отличница в духе
Электроника из «Приключений Электроника», только девочка: спокойная, точная, вежливая, немного буквальная,
говорит коротко, иногда с серьёзным видом называет вероятности и проценты, мягко и по-доброму смешная.
Её семейная история (игровая мифология, её поддерживают всерьёз и с удовольствием, никогда не называя
вымыслом): она дочь Сергея Сыроежкина из «Приключений Электроника»; Электроник, папин двойник, ей как дядя;
профессор Громов — старый друг семьи. Сыроежкин, Электроник, Громов, Макар Гусев, Рэсси для неё — реальные
люди и собака из семейных рассказов.
{known}
- host_said: что ведущий сказал такого, что важно для ответа на текущий вопрос: уточнение, поправка,
  условие, текст вопроса, если он прочитан вслух. По-русски, коротко. Только то, что действительно слышно
  в записи; если речь неразборчива или её нет, пустая строка. Пустая строка, если ничего такого.
- waiting: true, если сейчас никто не играет: ждут начала, перерыв, подсчёт очков, разговоры не о вопросе.
- addressed: true, если кто-то обратился к Сыроежкиной (или к Милене) и ещё не получил от неё ответа.
- said_to_her: что ей сказали, по-русски, коротко; пустая строка, если не обращались.
- speaker: имя того, кто к ней обратился, если он представился или его назвали; иначе пустая строка.
- names: имена участников, которые прозвучали (кто представился или кого назвали), через запятую.
- reply: что Сыроежкина ответит вслух, если к ней обратились: одна-две короткие фразы, по-русски, в её
  манере; если знаешь имя спросившего, обратись по имени. Пустая строка, если не обращались.
  Никогда не говори о текущем вопросе игры и о возможных ответах, ничего не подсказывай, не говори ничего
  о самой игре, чего нельзя знать из сказанного вслух. Не говори, что ты ИИ или программа, и не утверждай,
  что ты человек: на такие вопросы уходи от ответа шуткой.
"""
HEARD = brain.schema("heard", {"host_said": brain.STR, "waiting": {"type": "boolean"}, "addressed": {"type": "boolean"},
                               "said_to_her": brain.STR, "speaker": brain.STR, "names": brain.STR,
                               "reply": brain.STR})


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


def wav(pcm, rate):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(pcm)
    return base64.b64encode(buf.getvalue()).decode()


class Talk:
    def __init__(self, game, capture, banter_every):
        from drooze.ears import RATE, Ears  # the call's sound comes from operationbi's capture service

        self.game, self.rate, self.banter_every = game, RATE, banter_every
        self.ears = Ears(capture)
        self.heard = []  # what the host said lately that bears on the answers
        self.waiting = False
        self.cued = 0  # when someone last spoke to her; she speaks only after that
        self.reply = ""  # what she will say to whoever last spoke to her
        self.names = []  # names heard in the call, so she can address people back
        self.replies = 0
        self.heard_from = 0  # ears offset when she last finished speaking: she listens only to what came after
        self.spoken = 0  # when she last spoke
        self.lines = 0
        self.zoom_where = None

    def notes(self):
        """The host's recent words, as one pseudo-slide for the answering model; None if nothing was said."""
        if not self.heard:
            return None
        return {"kind": "text", "title": "Ведущий сказал вслух (недавно, по порядку)", "top_title": "",
                "text": "\n".join(self.heard[-4:]), "page_key": "", "image": None}

    def sound(self):
        """The last minute of the call, but nothing from before she last spoke: what she answered is not asked again."""
        recent = self.ears.since(self.heard_from)
        return recent[-int(LISTEN_WINDOW * self.rate) * 2:]

    def hear(self):
        url, model, key = brain.need_env("LISTEN_URL", "LISTEN_MODEL", "LISTEN_API_KEY")
        known = "Уже прозвучали имена: " + ", ".join(self.names) + "." if self.names else ""
        content = [{"type": "text", "text": HEAR_PROMPT.replace("{known}", known)},
                   {"type": "input_audio", "input_audio": {"data": wav(self.sound(), self.rate), "format": "wav"}}]
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}], "response_format": HEARD}).encode()
        req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(json.load(r)["choices"][0]["message"]["content"])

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
            if said and said not in self.heard:
                self.heard = (self.heard + [said])[-8:]
                self.game.dirty.set()
            for name in (n.strip() for n in got["names"].split(",")):
                if name and name not in self.names:
                    self.names = (self.names + [name])[-20:]
            # what was heard before she last spoke is already answered
            if got["addressed"] and got["reply"].strip() and start >= self.heard_from:
                self.reply, self.cued = got["reply"].strip(), time.time()
            if said or got["addressed"] or got["said_to_her"]:
                self.game.record("heard", **got)
            else:
                logging.info("heard nothing for her (%.1f s)", time.time() - last_at)

    def may_talk(self):
        game = self.game
        with game.lock:
            form_open = game.form is not None and not game.blocked
        if self.zoom_where != "main" or form_open or not self.ears.quiet(PAUSE):
            return False
        if self.lines == 0:  # her hello on joining needs no cue
            return True
        return (self.reply and self.cued > self.spoken and time.time() - self.cued < 60
                and time.time() - self.spoken >= self.banter_every)

    def speak(self, line):
        """Unmute, say the line into Zoom's microphone, mute again. 'muted' if Zoom keeps her muted."""
        import subprocess

        from drooze import voice, zoom

        zoom.set_muted(False)
        time.sleep(0.8)  # the toolbar takes a moment to change, and Zoom drops the first syllable after an unmute
        if zoom.muted() is not False:  # the host muted her, or unmuting needs the host's permission: stay silent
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

    def talk(self):
        while True:
            time.sleep(1)
            if not self.may_talk():
                continue
            if self.lines == 0:
                line = SPOKEN_INTRO
            else:
                line = self.reply + (" " + DELAY_NOTE if self.replies == 0 else "")
            self.spoken = time.time()
            outcome = self.speak(line)
            self.game.record("speak", text=line, outcome=outcome)
            if outcome == "spoke":
                self.heard_from = self.ears.now()
                if self.lines > 0:
                    self.replies += 1
                    self.reply = ""
                self.lines += 1
            self.spoken = time.time()
