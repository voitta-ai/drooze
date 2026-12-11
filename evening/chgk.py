"""ЧГК mode (--chgk): the host reads questions aloud in the Zoom call and there is no game site.

She hears each question (the ЧГК listener, prompts/chgk_listen.md, on the call's sound or its transcript), and
once it has been read in full answers it with the same answering model and prompt as on the site. Then she reads
her reasoning aloud, as a team discusses during the minute, and gives the answer when the host asks for it:
aloud, and to the host in private chat as a record. Her answer is frozen once given or once the minute is over;
nothing heard later changes it. While a question is in play the small talk of talk.py keeps quiet.

The log uses the site's event names (answer, commit with form chgk:<start HHMM>:<n>), so the summary after the game works
as it does for a site game. When the host says the game is over she may talk about it.
"""

import logging
import threading
import time

from drooze import brain as ears_brain
from drooze import prompt

from . import brain
from .practice import QUIZ, slide

LISTEN = "\n".join(l for l in prompt.load(__file__, "chgk_listen").splitlines() if not l.startswith("#"))
HEARD = ears_brain.schema("chgk_heard", {
    "question": ears_brain.STR,
    "kind": {"type": "string", "enum": ["open", "true_false", "choice", "clues", "none"]},
    "choices": {"type": "array", "items": ears_brain.STR},
    "complete": ears_brain.BOOL,
    "same_as_current": ears_brain.BOOL,
    "answer_announced": ears_brain.BOOL,
    "answer_requested": ears_brain.BOOL,
    "game_over": ears_brain.BOOL,
})
# Her reasoning is read out as it is written, so it must sound like her: answer.md is left as it was measured.
RULES = (QUIZ + " Ведущий читает вопрос вслух; у команды минута на обсуждение. Поле reason она прочитает вслух "
         "команде: пиши его от первого лица, в женском роде («я подумала», «я не уверена»), разговорно, "
         "без списков и скобок, и никогда не упоминай программы, модели, код или данные.")
WINDOW = 120  # seconds of the call the listener hears at once
STEP = 5  # seconds between listens while people talk
MINUTE = 60  # after the question is read; her answer is frozen then
WAIT_ANSWER = 25  # seconds she waits for her answer when called before it is ready


class Chgk:
    def __init__(self, game, talk):
        self.game, self.talk = game, talk
        self.model = ears_brain.llm("LISTEN")
        self.lock = threading.Lock()
        self.q = None  # the question in play
        self.count = 0
        self.run = time.strftime("%H%M")  # a restart (another round) does not reuse the first one's names

    def heard(self):
        t = self.talk
        with self.lock:
            known = self.q["text"] if self.q else ""
        text = LISTEN + (known or "(none yet)")
        said = t.transcript.since(max(0, t.ears.now() - WINDOW * t.rate * 2)) if t.transcript and t.transcript.alive() else ""
        if said:
            content = [{"type": "text", "text": text + "\n\nInstead of the sound, an automatic transcript of it "
                        "(no punctuation, no speaker labels):\n" + said}]
        else:
            content = [{"type": "text", "text": text}, ears_brain.sound(t.ears.last(WINDOW))]
        return ears_brain.chat(self.model, content, 30, HEARD)

    def listen(self):
        last = 0
        while True:
            time.sleep(1)
            self.tick()
            if time.time() - last < STEP or not self.talk.spoke_since(self.talk.ears.now() - STEP * self.talk.rate * 2):
                continue
            last = time.time()
            try:
                got = self.heard()
            except Exception as e:
                logging.warning("chgk listening: %s", e)
                continue
            self.apply(got)

    def apply(self, got):
        with self.lock:
            q = self.q
            if got["game_over"] and self.game.over is None:
                self.game.record("game_over", heard=True)
                self.game.over = self.game.summary()
            if q and got["answer_announced"] and not q["closed"]:
                q["closed"] = True
                self.game.record("answer_announced", form=q["form"])
                self.free()
            if q and got["answer_requested"] and q["complete_at"] and not q["given"]:
                threading.Thread(target=self.give, args=(q,), daemon=True).start()
            text = got["question"].strip()
            if not text or got["kind"] == "none":
                return
            if q and got["same_as_current"] and not q["closed"]:
                if len(text) > len(q["text"]) and not q["answering"]:
                    q["text"] = text
                    self.game.record("question", form=q["form"], text=text, complete=bool(q["complete_at"]))
            elif not (q and text == q["text"]):
                self.count += 1
                q = self.q = {"form": f"chgk:{self.run}:{self.count}", "text": text, "kind": got["kind"], "complete_at": None,
                              "answer": None, "answering": False, "given": False, "closed": False}
                with self.game.lock:
                    self.game.played = True
                    self.game.form = {"name": "chgk", "round": None, "entry": "", "key": q["form"]}  # talk.py keeps quiet
                self.game.record("question", form=q["form"], text=text, kind=got["kind"], complete=False)
            if got["complete"] and not q["complete_at"]:
                q["complete_at"] = time.time()
                q["answering"] = True
                self.game.record("question", form=q["form"], text=q["text"], complete=True)
                threading.Thread(target=self.answer, args=(q,), daemon=True).start()

    def free(self):
        """The question is done: small talk may resume (after talk.py's usual pause)."""
        with self.game.lock:
            self.game.form = None
            self.game.closed_at = time.time()

    def tick(self):
        with self.lock:
            q = self.q
            if q and q["complete_at"] and not q["given"] and time.time() - q["complete_at"] > MINUTE + 30:
                q["given"] = True  # nobody asked: frozen as it is, said in chat only
                threading.Thread(target=self.commit, args=(q, False), daemon=True).start()

    def answer(self, q):
        frame = self.talk.ears.frame()  # a picture on the shared screen goes with the question
        slides = [slide(q["text"], img=("image/jpeg", frame) if frame else None)]
        try:
            got = brain.fill(self.game.model, RULES, "open", slides)
        except Exception as e:
            logging.warning("chgk answering: %s", e)
            got = {"answer": "", "confidence": 0, "reason": ""}
        with self.lock:
            q["answer"] = got
        self.game.record("answer", form=q["form"], **{k: v for k, v in got.items() if not k.startswith("_")},
                         rung=got.get("_rung"))
        if q["given"] or q["closed"]:
            return
        reason = (got.get("reason") or "").strip()
        if reason:
            line = f"{reason} Моя версия: {got.get('answer') or 'пока нет'}."
            self.say(line, "reasoning")

    def give(self, q):
        """The host asked for the answer: say it (wait a little if it is not ready), and send it to the host."""
        with self.lock:
            if q["given"]:
                return
            q["given"] = True
        waited = time.time()
        while q["answer"] is None and time.time() - waited < WAIT_ANSWER:
            time.sleep(0.5)
        self.commit(q, True)

    def commit(self, q, aloud):
        answer = (q["answer"] or {}).get("answer", "").strip()
        self.game.record("commit", form=q["form"], body={"value": answer or "(нет ответа)"}, aloud=aloud)
        if aloud:
            outcome = self.say(f"Ответ: {answer}." if answer else "Ответа у меня нет, простите.", "answer")
        else:
            outcome = None
        if answer:
            from drooze import zoom

            sent = zoom.chat(f"{q['form'].rsplit(':', 1)[1]}. Ответ: {answer}")
            self.game.record("chat_answer", form=q["form"], sent=sent, after=outcome)
        with self.lock:
            if self.q is q:
                self.free()

    def say(self, line, kind):
        from .talk import DODGE, HUMAN

        if HUMAN.search(line):
            self.game.record("speak", text=line, outcome="claimed_human", kind=kind)
            line = DODGE
        outcome = self.talk.say(line)
        self.game.record("speak", text=line, outcome=outcome, kind=kind)
        return outcome
