"""ЧГК mode (--chgk): the host reads questions aloud in the Zoom call and there is no game site.

She hears each question (the ЧГК listener, prompts/chgk_listen.md, on the call's sound or its transcript), and
once it has been read in full answers it with the same answering model and prompt as on the site. With
--reason-aloud she reads her reasoning out, as a team discusses during the minute; she gives the answer when the host asks for it:
aloud, and to the host in private chat as a record. With --written (games where other teams hear the call) she
never says an answer or reasoning: she sends the answer in private chat before the minute is over, or when the host
asks for answers, and holds it until she is back in the main room if a breakout room keeps the host out of reach.
Her answer is frozen once given or once the minute is over; nothing heard later changes it. While a question is in play the small talk of talk.py keeps quiet.

The log uses the site's event names (answer, commit with form chgk:<start HHMM>:<n>), so the summary after the game works
as it does for a site game. When the host says the game is over she may talk about it.
"""

import difflib
import logging
import re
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
    "withdrawn": ears_brain.BOOL,
    "answer_requested": ears_brain.BOOL,
    "number": {"type": "integer"},
    "game_over": ears_brain.BOOL,
})
# Her reasoning is read out as it is written, so it must sound like her: answer.md is left as it was measured.
RULES = (QUIZ + " Ведущий читает вопрос вслух; у команды минута на обсуждение. Поле reason она прочитает вслух "
         "команде: пиши его от первого лица, в женском роде («я подумала», «я не уверена»), разговорно, "
         "без списков и скобок, и никогда не упоминай программы, модели, код или данные.")
# --classic: the rule of sport ЧГК that the agent cannot know from the question alone.
CLASSIC = " Классическое спортивное ЧГК: слово, которое есть в вопросе, не может быть ответом или его частью."
NO_SLIDES = (" Слайдов нет: вопрос только прочитан вслух, и перед тобой его запись на слух, возможно с ошибками "
             "расслышивания. Не упоминай слайд или экран.")
WINDOW = 120  # seconds of the call the listener hears at once
STEP = 5  # seconds between listens while people talk
MINUTE = 60  # after the question is read; her answer is frozen then
WRITTEN_AT = 45  # --written: seconds after the reading ends when she sends her answer unasked (chat takes ~8 s; 60 + 10 s window)
RETRY = 5  # seconds between tries to send a held written answer
WAIT_ANSWER = 25  # seconds she waits for her answer when called before it is ready
SETTLE = 3  # seconds of quiet after the host stops reading before she answers: "complete" comes early on a fragment
SETTLE_MAX = 15  # but no longer than this after the question was judged complete
REREAD = 1.3  # a re-read this much longer than the text she answered is answered again, if not yet given
SURE_ENOUGH = 15  # her reasoning is read out only at this confidence or more: below it she has no real version


def similar(a, b):
    """True if two hearings are of one question: the transcript and the listener reword it a little each time."""
    wa, wb = (re.sub(r"[^\w\s]", "", x.lower().replace("ё", "е")).split() for x in (a, b))
    if not wa or not wb:
        return False
    short, long_ = sorted((wa, wb), key=len)
    stems = lambda ws: [w[:5] for w in ws]  # Russian endings vary between hearings: пещерный, пещерной
    short, long_ = stems(short), stems(long_)
    head = short[:4]
    if any(long_[i:i + len(head)] == head for i in range(len(long_) - len(head) + 1)):
        return True
    return difflib.SequenceMatcher(None, short, long_[:len(short) + 3]).ratio() > 0.5


class Chgk:
    def __init__(self, game, talk):
        self.game, self.talk = game, talk
        self.model = ears_brain.llm("LISTEN")
        self.lock = threading.Lock()
        self.q = None  # the question in play
        self.count = 0
        self.run = time.strftime("%H%M")  # a restart (another round) does not reuse the first one's names
        self.floor = 0  # ears offset: what came before (a closed question, its announced answer) is not heard again
        self.held = []  # written answers not yet delivered (a breakout room keeps the host out of reach)
        self.sending, self.tried = False, 0

    def heard(self):
        t = self.talk
        with self.lock:
            known = self.q["text"] if self.q else ""
        text = LISTEN + (known or "(none yet)")
        # Only what came after her own last line and after the last closed question: hearing her reasoning, the
        # listener took "моя версия ..." for the host announcing the answer, and a closed question for a new one.
        start = max(0, t.ears.now() - WINDOW * t.rate * 2, t.heard_from, self.floor)
        said = t.transcript.since(start) if t.transcript and t.transcript.alive() else ""
        if said:
            content = [{"type": "text", "text": text + "\n\nInstead of the sound, an automatic transcript of it "
                        "(no punctuation, no speaker labels):\n" + said}]
        else:
            content = [{"type": "text", "text": text}, ears_brain.sound(t.ears.since(start))]
        return ears_brain.chat(self.model, content, 30, HEARD)

    def listen(self):
        last = 0
        while True:
            time.sleep(1)
            self.tick()
            if time.time() - last < STEP or not self.talk.spoke_since(self.talk.ears.now() - STEP * self.talk.rate * 2):
                continue
            if self.talk.voice.locked():  # she is speaking: what is heard now is her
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
            # An announced answer closes the question only once hers is given (or frozen): before that, "the answer"
            # in the call is most likely a team's version, or her own. A withdrawn question closes it at once.
            if q and not q["closed"] and (got["withdrawn"] or (got["answer_announced"] and q["given"])):
                q["closed"] = True
                self.floor = self.talk.ears.now()
                self.game.record("question_withdrawn" if got["withdrawn"] else "answer_announced", form=q["form"])
                self.free()
                return
            if q and got.get("number", 0) > 0:
                q["number"] = got["number"]
            if q and got["answer_requested"] and (q["complete_at"] or q["asked"]) and not q["said"]:
                self.talk.reply = ""  # her name was said, but for the answer: no small talk before it
                threading.Thread(target=self.give, args=(q,), daemon=True).start()
            text = got["question"].strip()
            if not text or got["kind"] == "none":
                return
            if q and q["closed"] and similar(text, q["text"]):
                return  # the closed question heard again (re-read, or still in the window): not a new one
            if q and not q["closed"] and (got["same_as_current"] or similar(text, q["text"])):
                if len(text) > len(q["text"]):
                    q["text"] = text
                    self.game.record("question", form=q["form"], text=text, complete=bool(q["complete_at"]))
                    asked = q["asked"]
                    if asked and not q["given"] and not q["reasked"] and len(text) >= REREAD * len(asked):
                        q["reasked"] = True  # read again more fully (the first reading was not all heard): once more
                        q["answering"] = True
                        threading.Thread(target=self.answer, args=(q,), daemon=True).start()
            else:
                if q and not q["closed"]:  # a new question: the last one is over, given or not
                    q["closed"] = True
                    if not q["given"] and q["answer"]:
                        q["given"] = True
                        threading.Thread(target=self.commit, args=(q, False), daemon=True).start()
                self.count += 1
                q = self.q = {"form": f"chgk:{self.run}:{self.count}", "text": text, "kind": got["kind"], "complete_at": None,
                              "answer": None, "answering": False, "given": False, "closed": False, "asked": "",
                              "reasked": False, "said": False, "number": got.get("number") or 0,
                              "frame": self.see()}
                with self.game.lock:
                    self.game.played = True
                    self.game.form = {"name": "chgk", "round": None, "entry": "", "key": q["form"]}  # talk.py keeps quiet
                self.game.record("question", form=q["form"], text=text, kind=got["kind"], complete=False)
            if got["complete"] and not q["complete_at"] and not q["answering"]:
                q["complete_at"] = time.time()
                q["frame"] = self.see() or q["frame"]  # the slide as the reading ends, before any breakout room opens
                q["answering"] = True
                self.game.record("question", form=q["form"], text=q["text"], complete=True)
                threading.Thread(target=self.answer, args=(q,), daemon=True).start()

    def see(self):
        return self.talk.ears.frame() if self.game.args.slides else None

    def free(self):
        """The question is done: small talk may resume (after talk.py's usual pause)."""
        with self.game.lock:
            self.game.form = None
            self.game.closed_at = time.time()

    def tick(self):
        with self.lock:
            q = self.q
            if self.game.args.written:  # sent unasked before the minute is over, waiting for it if still thinking
                if q and q["complete_at"] and not q["said"] and time.time() - q["complete_at"] > WRITTEN_AT:
                    threading.Thread(target=self.give, args=(q,), daemon=True).start()
            elif q and q["complete_at"] and not q["given"] and time.time() - q["complete_at"] > MINUTE + 30:
                q["given"] = True  # nobody asked: frozen as it is, said in chat only
                threading.Thread(target=self.commit, args=(q, False), daemon=True).start()
            if self.held and not self.sending and time.time() - self.tried > RETRY:
                self.sending, self.tried = True, time.time()
                threading.Thread(target=self.deliver, daemon=True).start()

    def answer(self, q):
        settle = time.time()  # let the host finish: the text keeps growing while the listener hears more
        while not self.talk.ears.quiet(SETTLE) and time.time() - settle < SETTLE_MAX:
            time.sleep(0.5)
        with self.lock:
            asked = q["asked"]
            text = q["asked"] = q["text"]
        frame = q["frame"]  # the shared screen, in games that use it (--slides), taken while the question was up
        slides = [slide(text, img=("image/jpeg", frame) if frame else None)]
        rules = RULES + (CLASSIC if self.game.args.classic else "") + ("" if self.game.args.slides else NO_SLIDES)
        try:
            got = brain.fill(self.game.model, rules, "open", slides)
        except Exception as e:
            logging.warning("chgk answering: %s", e)
            got = {"answer": "", "confidence": 0, "reason": ""}
        before = (q["answer"] or {}).get("answer", "").strip()
        answer = (got.get("answer") or "").strip()
        with self.lock:
            q["answering"] = False
            if not answer:  # nothing to answer yet (a fragment): wait for the question to be heard complete again
                q["complete_at"] = None
            else:
                q["answer"] = got
        self.game.record("answer", form=q["form"], **{k: v for k, v in got.items() if not k.startswith("_")},
                         rung=got.get("_rung"), text=text)
        if q["given"] or q["closed"] or not answer or (asked and answer == before) or got.get("confidence", 0) < SURE_ENOUGH:
            return  # silent: nothing to say, too late, or the same version again after a re-read
        reason = (got.get("reason") or "").strip()
        if reason and self.game.args.reason_aloud and not self.game.args.written:
            line = f"{reason} Моя версия: {got.get('answer') or 'пока нет'}."
            self.say(line, "reasoning")

    def give(self, q):
        """The host asked for the answer: say it (wait a little if it is not ready), and send it to the host. Asked
        after her answer was frozen (the host gave a long minute), she still says the frozen answer."""
        with self.lock:
            if q["said"]:
                return
            q["said"] = True
            if q["given"] and self.game.args.written:  # sent in chat already, and nothing is said aloud
                return
            if q["given"]:  # frozen and sent in chat already: only say it
                answer = (q["answer"] or {}).get("answer", "").strip()
                threading.Thread(target=self.say, args=(f"Ответ: {answer}." if answer else "Ответа у меня нет, простите.",
                                                        "answer"), daemon=True).start()
                return
            q["given"] = True
        waited = time.time()
        while q["answer"] is None and time.time() - waited < WAIT_ANSWER:
            time.sleep(0.5)
        self.commit(q, not self.game.args.written)

    def commit(self, q, aloud):
        answer = (q["answer"] or {}).get("answer", "").strip()
        self.game.record("commit", form=q["form"], body={"value": answer or "(нет ответа)"}, aloud=aloud)
        if aloud:
            outcome = self.say(f"Ответ: {answer}." if answer else "Ответа у меня нет, простите.", "answer")
        else:
            outcome = None
        if answer:
            from drooze import zoom

            # the number the host gave the question if it was heard, else her own count
            text = f"Вопрос {q['number'] or q['form'].rsplit(':', 1)[1]}. Ответ: {answer}"
            if self.game.args.team_name:
                text = f"«{self.game.args.team_name}». " + text
            sent = zoom.chat(text, to=self.game.args.answer_to)
            self.game.record("chat_answer", form=q["form"], sent=sent, after=outcome)
            if not sent and self.game.args.written:  # held until the host can be reached (back from a breakout room)
                with self.lock:
                    self.held.append((q["form"], text))
        with self.lock:
            if self.q is q:
                self.free()

    def deliver(self):
        """Send the held written answers, oldest first, if the host can be reached now."""
        from drooze import zoom

        try:
            while self.held and zoom.state() == "main":
                form, text = self.held[0]
                sent = zoom.chat(text, to=self.game.args.answer_to)
                self.game.record("chat_answer", form=form, sent=sent, held=True)
                if not sent:
                    break
                with self.lock:
                    self.held.pop(0)
        except Exception as e:  # the client redraws its windows under us
            logging.warning("chgk delivering: %s", e)
        finally:
            self.sending = False

    def say(self, line, kind):
        from .talk import DODGE, HUMAN

        if HUMAN.search(line):
            self.game.record("speak", text=line, outcome="claimed_human", kind=kind)
            line = DODGE
        outcome = self.talk.say(line)
        self.game.record("speak", text=line, outcome=outcome, kind=kind)
        return outcome
