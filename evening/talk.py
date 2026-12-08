"""Сыроежкина's ears and voice in the Zoom call.

Listening: while someone is talking, the last minute of the call is sent to the LISTEN_ model (see
.env.example) every LISTEN_EVERY seconds. What the host says that bears on the answers (a clarification,
a correction, a question read aloud) goes to the answering model next to the slides; being spoken to is her cue
to talk.

Talking: once on joining, a short hello, unasked; her first name, Милена, only when someone asks it. After that only when someone in the call speaks to her
(the listener hears her addressed), no form is open on the site and the call has gone quiet; at most once
every --banter-every seconds, a line in the manner of Электроник, as a schoolgirl. No
line says anything about the game she could only know from the site. Only the host is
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
LISTEN_EVERY = 15

# Only the host is told she is an AI; the others learn it at the end. No line says she is a person either.
SPOKEN_INTRO = "Привет, это Сыроежкина."  # said once on joining, without being spoken to
NAME_LINE = "Меня зовут Милена. Милена Сыроежкина."  # said when someone asks her name
BANTER = [
    "Играю отдельной командой, в своей комнате, по приглашению Гриши. Ответы сдаю через сайт игры, как все. "
    "Вероятность того, что игра мне понравится, оцениваю как высокую.",
    "Я учусь улыбаться. Сейчас я улыбаюсь. Это заметно?",
    "Сыроежкина на связи. Эмоции: спокойствие. Готовность: сто процентов.",
    "Мне нравится эта игра. Кажется, это первое, что я делаю не для других, а для себя.",
    "Обещаю не подсказывать другим командам. Это было бы нечестно.",
    "Сообщаю: таблица умножения у меня в порядке. Проверено.",
    "Вас много команд, а я одна. Зато без интернета: сегодня только то, что я знаю сама.",
    "Я всегда спокойна. Говорят, в Преферансе это полезно.",
    "Пока перерыв: до конца игры, по моим расчётам, осталось меньше, чем было в начале. Это точно.",
    "Прекрасное далёко, не будь ко мне жестоко. Простите, это у меня само.",
]

HEAR_PROMPT = """Это последняя минута звука Zoom-звонка русскоязычной интеллектуальной игры (квиз «Без дураков»).
Ведущий показывает вопросы на сайте и иногда читает или поясняет их вслух; команды ждут, болтают или думают.
В звонке есть участница «Сыроежкина» (её зовут Милена), она играет одна.

- host_said: что ведущий сказал такого, что важно для ответа на текущий вопрос: уточнение, поправка,
  условие, текст вопроса, если он прочитан вслух. По-русски, коротко. Пустая строка, если ничего такого.
- waiting: true, если сейчас никто не играет: ждут начала, перерыв, подсчёт очков, разговоры не о вопросе.
- addressed: true, если кто-то обратился к Сыроежкиной.
- asked_name: true, если её спросили, как её зовут (имя).
- said_to_her: что ей сказали, по-русски, коротко; пустая строка, если не обращались.
"""
HEARD = brain.schema("heard", {"host_said": brain.STR, "waiting": {"type": "boolean"}, "addressed": {"type": "boolean"},
                               "said_to_her": brain.STR, "asked_name": {"type": "boolean"}})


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
        self.name_asked = 0  # when someone last asked her name
        self.spoken = 0  # when she last spoke
        self.lines = 0
        self.zoom_where = None

    def notes(self):
        """The host's recent words, as one pseudo-slide for the answering model; None if nothing was said."""
        if not self.heard:
            return None
        return {"kind": "text", "title": "Ведущий сказал вслух (недавно, по порядку)", "top_title": "",
                "text": "\n".join(self.heard[-4:]), "page_key": "", "image": None}

    def hear(self):
        url, model, key = brain.need_env("LISTEN_URL", "LISTEN_MODEL", "LISTEN_API_KEY")
        content = [{"type": "text", "text": HEAR_PROMPT},
                   {"type": "input_audio", "input_audio": {"data": wav(self.ears.last(LISTEN_WINDOW), self.rate), "format": "wav"}}]
        body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}], "response_format": HEARD}).encode()
        req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=40) as r:
            return json.loads(json.load(r)["choices"][0]["message"]["content"])

    def listen(self):
        while True:
            time.sleep(LISTEN_EVERY)
            if self.ears.quiet(LISTEN_EVERY):
                continue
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
            if got["addressed"] or got["asked_name"]:
                self.cued = time.time()
            if got["asked_name"]:
                self.name_asked = time.time()
            if said or got["addressed"]:
                self.game.record("heard", **got)

    def may_talk(self):
        game = self.game
        with game.lock:
            form_open = game.form is not None and not game.blocked
        if self.zoom_where != "main" or form_open or not self.ears.quiet(3):
            return False
        if self.lines == 0:  # her hello on joining needs no cue
            return True
        return (self.cued > self.spoken and time.time() - self.cued < 120
                and time.time() - self.spoken >= (0 if self.name_asked > self.spoken else self.banter_every))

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
            time.sleep(3)
            if not self.may_talk():
                continue
            naming = self.lines > 0 and self.name_asked > self.spoken
            line = (SPOKEN_INTRO if self.lines == 0 else NAME_LINE if naming
                    else BANTER[(self.lines - 1) % len(BANTER)])
            self.spoken = time.time()
            outcome = self.speak(line)
            self.game.record("speak", text=line, outcome=outcome)
            if outcome == "spoke" and not naming:
                self.lines += 1  # a line she could not say is kept for the next chance
            self.spoken = time.time()
