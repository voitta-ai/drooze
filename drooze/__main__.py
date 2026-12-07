"""Др. Уз: an agent that joins a «Что? Где? Когда?» game on Zoom as its own one-member team.

It joins the meeting in the Zoom desktop client, says who it is and asks the host how to submit answers,
then hears each question, keeps one state per question and commits one answer when the minute is up.

Needs operationbi's capture service running on this Mac (capture/capturectl start --host 127.0.0.1) for
the call's sound and the screen, and LISTEN_ and ANSWER_ model settings in .env (see .env.example).
"""

import argparse
import datetime
import json
import logging
import os
import threading
import time

from dotenv import load_dotenv

from . import brain, voice, zoom
from .ears import Ears

SPOKEN_NAME = "Доктор Уз"  # the display name «Др. Уз» is not read out well by a speech engine
INTRO = (
    f"Добрый вечер! Говорит {SPOKEN_NAME}. Я ИИ-агент, не человек. Я здесь по приглашению Гриши "
    "и играю отдельной командой из одного участника. Подскажите, пожалуйста, как и куда отправлять ответы?"
)
ASK_AGAIN = f"Это {SPOKEN_NAME}, ИИ-агент. Простите, я не расслышал: как и куда мне отправлять ответы?"
GOODBYE = "Понял, спасибо. Не буду мешать, хорошей игры!"
THANKS = "Спасибо, понял."
CHAT_INTRO = (
    f"Добрый вечер! Я {SPOKEN_NAME}, ИИ-агент, не человек. Я здесь по приглашению Гриши и играю отдельной "
    "командой из одного участника. Ответы буду присылать вам личным сообщением в этом чате. "
    "Я не читаю чат: если нужно иначе, скажите, пожалуйста, Грише."
)

WINDOW = 120  # seconds of sound the listener hears at once
STEP = 5  # seconds between listens


class Game:
    def __init__(self, args, ears, out):
        self.args, self.ears, self.out = args, ears, out
        self.listen_llm, self.answer_llm = brain.llm("LISTEN"), brain.llm("ANSWER")
        self.lock = threading.Lock()
        self.current = None  # the question in play
        self.count = 0
        self.applied = 0  # number of the latest listen whose result was used
        self.sink = args.sink

    def record(self, event, **fields):
        line = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "event": event, **fields}
        logging.info("%s %s", event, json.dumps(fields, ensure_ascii=False))
        with open(self.out, "a") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    # -- hearing ---------------------------------------------------------------------------------

    def listen_once(self, number):
        pcm = self.ears.last(WINDOW)
        with self.lock:
            known = self.current["text"] if self.current else ""
        try:
            heard = brain.hear_question(self.listen_llm, pcm, known)
        except Exception as e:  # keep listening through API hiccups
            logging.warning("listening: %s", e)
            return
        with self.lock:
            if number < self.applied:  # a slower, older listen
                return
            self.applied = number
            self.apply(heard)

    def apply(self, heard):
        """Fold one hearing into the question in play. A hearing never replaces a fuller text with a fragment."""
        q = self.current
        if heard["answer_announced"] and q and not q["closed"]:
            q["closed"] = True
            self.record("answer_announced", n=q["n"], committed=q["committed"])
        text = heard["question"].strip()
        if not text or heard["kind"] == "none":
            return
        changed = False
        if q and heard["same_as_current"] and not q["closed"]:
            if len(text) > len(q["text"]):
                q["text"], q["kind"], changed = text, heard["kind"], True
        elif not (q and text == q["text"]):
            self.count += 1
            q = self.current = {
                "n": self.count, "text": text, "kind": heard["kind"], "answer": None, "answered_text": None,
                "complete_at": None, "committed": False, "closed": False,
            }
            changed = True
        if heard["complete"] and not q["complete_at"]:
            q["complete_at"] = time.time()
        if changed:
            self.record("question", n=q["n"], kind=q["kind"], text=q["text"], complete=bool(q["complete_at"]))
            threading.Thread(target=self.answer, args=(q, q["text"]), daemon=True).start()

    def answer(self, q, text):
        try:
            a = brain.answer(self.answer_llm, text, q["kind"], self.ears.frame())
        except Exception as e:
            logging.warning("answering: %s", e)
            return
        with self.lock:
            # only an answer to the fullest text heard counts, and only until the answer is committed
            if q["committed"] or len(text) < len(q["answered_text"] or ""):
                return
            q["answer"], q["answered_text"] = a, text
        self.record("answer", n=q["n"], **a)

    # -- committing ------------------------------------------------------------------------------

    def commit(self, why):
        """Submit the answer to the question in play, once."""
        with self.lock:
            q = self.current
            if not q or q["committed"] or not q["answer"]:
                return
            q["committed"] = True
        answer = q["answer"]["answer"]
        self.record("commit", n=q["n"], answer=answer, why=why, sink=self.sink)
        if self.sink == "speak":
            voice.say(f"{SPOKEN_NAME}. Ответ: {answer}.")
        elif self.sink in ("chat_to_host", "chat_to_everyone"):
            if not zoom.chat(f"Ответ: {answer}", everyone=self.sink == "chat_to_everyone"):
                self.record("commit_failed", n=q["n"], sink=self.sink)

    def due(self):
        with self.lock:
            q = self.current
            return bool(q and not q["committed"] and q["complete_at"] and time.time() - q["complete_at"] >= self.args.think)

    # -- the host --------------------------------------------------------------------------------

    def introduce(self):
        """Say who the agent is, ask how to submit answers, and act on the reply. False if it must leave."""
        for attempt, text in enumerate((INTRO, ASK_AGAIN)):
            waited = time.time()
            while not self.ears.quiet(2.5) and time.time() - waited < 90:  # do not talk over anyone
                time.sleep(0.5)
            mark = self.ears.now()
            voice.say(text)
            time.sleep(self.args.reply_wait)
            try:
                reply = brain.host_reply(self.listen_llm, self.ears.since(mark))
            except Exception as e:
                logging.warning("understanding the host: %s", e)
                continue
            self.record("host_reply", attempt=attempt + 1, **reply)
            if reply["allowed"] == "no":
                voice.say(GOODBYE)
                return False
            if reply["replied"] and reply["channel"] != "unclear":
                if self.sink == "auto":
                    self.sink = reply["channel"]
                voice.say(THANKS)
                break
        if self.sink in ("auto", "form"):  # nothing it can act on: keep the answers to itself
            self.record("sink_fallback", was=self.sink, now="log")
            self.sink = "log"
        return True

    # -- the game --------------------------------------------------------------------------------

    def play(self):
        where, last_listen, number, gone = zoom.state(), 0, 0, None
        while True:
            time.sleep(1)
            try:
                zoom.accept_prompts()
                now = zoom.state()
            except Exception as e:  # the client redraws its windows under us
                logging.warning("zoom: %s", e)
                continue
            if now != where:
                self.record("zoom", was=where, now=now)
                if where == "room" and now == "main":
                    self.commit("back from the room")  # being brought back is the deadline
                where = now
            if now == "out":
                gone = gone or time.time()
                if time.time() - gone > 60:
                    self.record("left")
                    return
                continue
            gone = None
            # chat from a breakout room does not reach the host, so there the answer waits for the return
            if self.due() and not (now == "room" and self.sink.startswith("chat")):
                self.commit("time is up")
            if time.time() - last_listen >= STEP and not self.ears.quiet(30):
                last_listen, number = time.time(), number + 1
                threading.Thread(target=self.listen_once, args=(number,), daemon=True).start()


def main():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--zoom-host", default="zoom.us", help="host of the meeting link, such as us02web.zoom.us")
    p.add_argument("--meeting", help="meeting ID to join; without it, the meeting the client is already in is used")
    p.add_argument("--passcode", default=os.environ.get("ZOOM_PASSCODE"), help="default: ZOOM_PASSCODE")
    p.add_argument("--name", default="Др. Уз", help="display name (default: %(default)s)")
    p.add_argument("--capture", default="http://127.0.0.1:8765", help="operationbi capture service (default: %(default)s)")
    p.add_argument("--sink", default="auto", choices=["auto", "log", "speak", "chat_to_host", "chat_to_everyone"],
                   help="where answers go; auto takes it from the host's reply, and logs only if that is unclear")
    p.add_argument("--think", type=float, default=45, help="seconds after a question is read before its answer is committed")
    p.add_argument("--reply-wait", type=float, default=35, help="seconds to listen for the host's reply to the introduction")
    p.add_argument("--chat-intro", action="store_true", help="introduce itself to the host in a private chat message instead of speaking")
    p.add_argument("--no-intro", action="store_true", help="do not speak; listen and log answers only")
    args = p.parse_args()

    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(__file__)), ".env"))
    day = os.path.join("games", datetime.date.today().isoformat())
    os.makedirs(day, exist_ok=True)
    logging.basicConfig(
        format="%(asctime)s %(message)s", level=logging.INFO,
        handlers=[logging.StreamHandler(), logging.FileHandler(os.path.join(day, "drooze.log"))],
    )
    game = Game(args, Ears(args.capture), os.path.join(day, "events.jsonl"))

    if args.meeting:
        zoom.join(args.zoom_host, args.meeting, args.name, args.passcode)
    waited = time.time()
    while zoom.state() not in ("main", "room"):  # the waiting room, until the host lets the agent in
        if time.time() - waited > 1800:
            raise SystemExit("not admitted to the meeting within 30 minutes")
        time.sleep(2)
        zoom.accept_prompts()
    game.record("joined", name=args.name)
    time.sleep(3)
    if not zoom.set_audio_devices():
        game.record("audio_devices_not_set")
    zoom.set_muted(True)
    if args.chat_intro:  # silent: nothing is said out loud, and answers go to the host privately
        while zoom.state() != "main":  # the host is not reachable from a breakout room
            time.sleep(2)
        sent = zoom.chat(CHAT_INTRO)
        game.record("chat_intro", sent=sent)
        if game.sink == "auto":
            game.sink = "chat_to_host" if sent else "log"
    elif args.no_intro:
        if game.sink == "auto":
            game.sink = "log"
    elif not game.introduce():
        zoom.leave()
        return
    game.play()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
