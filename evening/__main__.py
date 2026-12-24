"""Сыроежкина at «Вечерний Зум»: plays an Аскеров-style game (Выбор, Преферанс, Аукцион, Разоблачение, Момент истины)
as its own team through the game site evening-zoom.club, and optionally sits in the Zoom call.

The site pushes every team the slide on show, the answer form that is open, the timer and the block
that closes the form. The agent reads each slide the server pushes, fills in the open form with the
answering model, and saves it, again whenever a new slide changes its answer, until the form closes.

The team's login comes from EZ_USER and EZ_PASSWORD in .env, which is read again every few seconds, so
they can be added once the host hands them out. Until then, and always with --observe, nothing is saved:
the answers are only logged.
"""

import argparse
import datetime
import json
import logging
import math
import os
import re
import subprocess
import threading
import time

from dotenv import load_dotenv

from . import brain
from .site import Site

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SPOKEN_NAME = "Сыроежкина"  # her first name, Милена (after her voice), only when someone asks
# Сыроежкина: a schoolgirl take on Электроник. Calm, exact, polite, a little literal, and keen to become human.
# This message goes privately to the host, who knows and may announce her team to the others.
CHAT_INTRO = (
    f"Добрый вечер. Я {SPOKEN_NAME}, ИИ-агент, то есть не человек, хотя очень стараюсь. Играю отдельной командой "
    "из одного участника, в своей комнате, по приглашению Гриши. Ответы сдаю через сайт игры, как все команды. "
    "Чат я не читаю: если что-то нужно, скажите, пожалуйста, Грише. Вероятность того, что игра мне понравится, "
    "оцениваю как высокую."
)
# ЧГК mode (--chgk): no site; she answers aloud when called, and to the host in this chat as a record.
CHAT_INTRO_CHGK = (
    f"Добрый вечер. Я {SPOKEN_NAME}, ИИ-агент, то есть не человек, хотя очень стараюсь. Играю отдельной командой "
    "из одного участника, по приглашению Гриши. {reasoning}{answers}Чат я не читаю: если что-то нужно, скажите, "
    "пожалуйста, Грише."
)
CHGK_ANSWERS = {False: "Ответ скажу, когда вы меня спросите, и продублирую вам сюда, в личный чат. ",
                True: "Вслух ничего не говорю; ответы присылаю письменно, сюда, в личный чат. "}
CHGK_REASONING = {True: "Во время минуты рассуждаю вслух. ", False: "Во время минуты думаю молча. "}
EXCHANGE_BETS = [100, 300, 500, 700, 1000]
TEXT_FORMS = {"pref", "numbers", "moment", "reveal", "exchange", "genium", "genium_tab", "sprint", "sprint_tab",
              "sprint_final_tab", "sprint_mini_tab"}
KEEP_SLIDES = 15  # the most slides the model is shown at once
WITH_FORM = 5  # seconds: a slide pushed this shortly before a form opens belongs to that form's question
SAVES_PER_FORM = 8  # a question re-saved more often than this is left as it is (per question in multi-question forms)
SAVES_PER_MINUTE = 12  # across all forms


class Game:
    def __init__(self, args, day):
        self.args, self.day = args, day
        self.model = brain.Waterfall()
        self.site = Site(self.on_event)
        self.lock = threading.Lock()
        self.dirty = threading.Event()
        self.slides = []  # ((push, place in the push), slide) shown since the last form closed
        self.tiles = []  # Эхо: its task and pictures, once the server has shown them
        self.seq = 0
        self.seq_at = 0  # when the latest slide push came
        self.min_seq = 0  # pushes older than this belong to an earlier question
        self.form = None  # the open form: name, round, entry, key
        self.blocked = False
        # nothing is asked yet: a form may be open, but no slide other than the title (H0) has been shown, only
        # perhaps the table. ЧГК mode has no site and no slides.
        self.home = not args.chgk
        self.played = False  # a form has been open for answers: the game has begun
        self.recorder = None  # with --record: video of the talk before and after the game
        self.over = None  # once the game has ended: a summary of its forms, for talking about it
        self.closed_at = 0  # when the last form closed (blocked, or no form)
        self.saved = {}  # form key -> the value last saved for it
        self.login_tried = None
        self.submit = True  # EZ_SUBMIT=off in .env stops every save at once, without stopping the agent
        self.saves = {}  # (form key, question index) -> how many times that question was saved
        self.save_times = []
        self.talk = None  # ears and voice in the call, with --listen
        self.revealed = {}  # Разоблачение riddle -> the form (clue) its answer was saved at

    def summary(self):
        """The game as she played it, from today's log: per form, the answer behind its last save, with its reason
        and confidence, and what was saved; then the answers the host announced (on slides and aloud). For talking
        about the game once it is over."""
        answers, saved, announced, latest = {}, {}, [], {}
        with open(os.path.join(self.day, "events.jsonl")) as f:
            for line in f:
                e = json.loads(line)
                if e["event"] == "answer":
                    latest[e["form"]] = e
                elif e["event"] in ("commit", "would_save"):  # would_save: what --observe would have saved
                    body = e["body"]
                    vals = [body[k] for k in ("val1", "val2", "val3", "val4", "val5") if body.get(k)]
                    saved[e["form"]] = body.get("value") or body.get("pairs_text") or "; ".join(vals or body.get("answers") or []) or body
                    if e["form"] in latest:
                        answers[e["form"]] = latest[e["form"]]  # a save follows the answer it carries
                elif e["event"] == "slide" and (e.get("key") or "").endswith("_answer"):
                    announced.append(f"{e['key']}: {e.get('title') or ''} {e.get('text') or ''}".strip()[:300])
                elif e["event"] == "heard" and (e.get("announced") or "").strip():
                    announced.append(e["announced"].strip()[:300])
        lines = []
        for form, a in answers.items():
            said = a.get("answer") or a.get("value") or a.get("letters") or [i.get("answer") for i in a.get("items", [])]
            lines.append(f"{form}: ответ {said}; уверенность {a.get('confidence', '')}; сдано {saved.get(form, 'ничего')}; "
                         f"почему: {a.get('reason', '')}"[:500])
        return "\n".join(lines + ["Ответы, которые объявил ведущий:"] + announced)

    def record(self, event, **fields):
        line = {"at": datetime.datetime.now().isoformat(timespec="seconds"), "event": event, **fields}
        logging.info("%s %s", event, json.dumps(fields, ensure_ascii=False)[:600])
        with open(os.path.join(self.day, "events.jsonl"), "a") as f:
            f.write(json.dumps(line, ensure_ascii=False) + "\n")

    # -- what the site pushes ----------------------------------------------------------------------

    def on_event(self, msg):
        kind = msg.get("type")
        if kind == "page":
            name = msg.get("name")
            if name == "single":
                pages = [(msg.get("id"), msg.get("page_key"))]
                self.home = msg.get("page_key") == "H0"
            elif name == "multi":
                pages = [(msg.get(f"id{i}"), msg.get(f"key{i}")) for i in range(1, 7) if msg.get(f"id{i}")]
                self.home = False
            else:
                if name == "echo":
                    self.home = False
                self.record("page", name=name, page=msg.get("page"))
                if name == "echo":  # one push shows the task and all fifteen pictures
                    threading.Thread(target=self.load_echo, daemon=True).start()
                if name == "trophy" and self.over is None:  # the final standings: the game is over
                    self.over = self.summary()
                    self.record("game_over")
                return
            with self.lock:
                if self.form and not self.blocked and not self.home:
                    self.played = True
                self.seq += 1
                seq, self.seq_at = self.seq, time.time()
            for place, (page, key) in enumerate(pages):
                threading.Thread(target=self.load_slide, args=((seq, place), page, key), daemon=True).start()
        elif kind == "answer":
            name = msg.get("name")
            with self.lock:
                if not name or name == "none" or msg.get("reset"):
                    if self.form:
                        self.closed_at = time.time()
                    self.form = None
                else:
                    key = f"{name}:{msg.get('entry', '')}:{msg.get('round', '')}"
                    if not self.form or self.form["key"] != key:
                        self.form = {"name": name, "round": msg.get("round"), "entry": msg.get("entry") or "", "key": key}
                        self.new_question()
                    else:
                        return
            self.record("form", **(self.form or {"name": None}))
            self.dirty.set()
        elif kind == "block":
            with self.lock:
                was, self.blocked = self.blocked, bool(msg.get("block"))
                if not self.blocked and self.form and not self.home:
                    self.played = True
                if self.blocked and not was:
                    self.closed_at = time.time()
                    self.slides = []  # what is shown after a form closes belongs to the next one
            self.record("block", block=self.blocked)
            if not self.blocked:
                self.dirty.set()
        elif kind in ("timer", "answer_revealed", "start_game", "calc"):  # calc: the site's scoring, for calibration later
            self.record(kind, **{k: v for k, v in msg.items() if k != "type"})

    def new_question(self):
        """A new form opened: drop the slides and the host's remarks of earlier questions, so its first answer
        is not made from them. The slide push that came with the form (just before it, or after it) stays.
        Called with the lock held."""
        self.min_seq = self.seq if time.time() - self.seq_at <= WITH_FORM else self.seq + 1
        self.slides = [(seq, slide) for seq, slide in self.slides if seq[0] >= self.min_seq]
        if self.talk:
            self.talk.heard = []

    def load_slide(self, seq, page, key):
        try:
            slide = self.site.slide(page, key)
        except Exception as e:
            self.record("slide_failed", page=page, key=key, error=str(e))
            return
        self.log_slide(page, key, slide)
        if (key or "").endswith("_answer"):
            return  # the announced answer: logged for scoring, never shown to the model as a question
        with self.lock:
            if seq[0] < self.min_seq:
                return  # it finished loading after a newer question's form opened
            # the site pushes a page again after a reconnection: the slide is shown once, at its latest place
            again = [s for s, old in self.slides if key and old["page_key"] == key]
            if any(s > seq for s in again):
                return
            self.slides = [s for s in self.slides if s[0] not in again] + [(seq, slide)]
            self.slides.sort(key=lambda s: s[0])
            del self.slides[:-KEEP_SLIDES]
        self.dirty.set()

    def load_echo(self):
        """Эхо: the task and the pictures are shown to the model together, not one by one as they load. They are kept
        apart from the other slides, which a closing form clears."""
        try:
            tiles = self.site.echo_tiles()
        except Exception as e:
            self.record("slide_failed", page="echo", key="EC", error=str(e))
            return
        for page, key, slide in tiles:
            self.log_slide(page, key, slide)
        self.tiles = [slide for _, _, slide in tiles]
        self.dirty.set()

    def log_slide(self, page, key, slide):
        image_file = None
        if slide["image"]:
            image_file = os.path.join(self.day, "slides", f"{page}-{key or 'x'}".replace("/", "_") + ".img")
            os.makedirs(os.path.dirname(image_file), exist_ok=True)
            with open(image_file, "wb") as f:
                f.write(slide["image"][1])
        self.record("slide", page=page, key=key, title=slide["title"], top_title=slide["top_title"],
                    text=slide["text"], image=image_file)

    # -- the team's login --------------------------------------------------------------------------

    def watch_login(self):
        env = os.path.join(ROOT, ".env")
        while True:
            load_dotenv(env, override=True)
            submit = (os.environ.get("EZ_SUBMIT") or "on").strip().lower() not in ("off", "0", "no", "false")
            if submit != self.submit:
                self.submit = submit
                self.record("submit", on=submit)
            creds = (os.environ.get("EZ_USER") or "", os.environ.get("EZ_PASSWORD") or "")
            if all(creds) and not self.site.team_id and creds != self.login_tried:
                self.login_tried = creds  # a refused login is tried again only once the values change
                try:
                    error = self.site.login(*creds)
                except Exception as e:
                    error = str(e)
                self.record("login", team=self.site.team_name, team_id=self.site.team_id, error=error)
                if not error:
                    self.dirty.set()
            time.sleep(5)

    # -- filling in forms --------------------------------------------------------------------------

    def work(self):
        while True:
            self.dirty.wait()
            self.dirty.clear()
            with self.lock:
                form, blocked, slides = self.form, self.blocked, [s for _, s in self.slides]
            notes = self.talk.notes() if self.talk else None
            if notes:
                slides.append(notes)
            if not form or blocked or self.home:
                continue
            try:
                self.fill(form, slides)
            except Exception as e:
                self.record("fill_failed", form=form["key"], error=str(e))

    def fill(self, form, slides):
        name, entry = form["name"], form["entry"]
        rnd = int(form["round"]) if str(form["round"]).lstrip("-").isdigit() else 0
        if name == "wager":
            return self.wager(form, entry, rnd, slides)
        if name in ("choice1", "choice2"):
            got = brain.fill(self.model, brain.RULES[name], name, slides, self.saved_text(form))
            value = "".join(i["answer"] + ("1" if i["confidence"] >= self.args.double_at else "0") for i in got["items"])
            self.record("answer", form=form["key"], value=value, items=got["items"], reason=got["reason"])
            return self.save(form, {"name": name, "module": name, "round": 0, "value": value})
        if name == "auction":
            got = brain.fill(self.model, brain.RULES["auction"], "auction", slides, self.saved_text(form))
            values = [i["answer"].strip() for i in got["items"]]
            self.record("answer", form=form["key"], items=got["items"], reason=got["reason"])
            if not any(values):
                return
            body = {"name": "auction", "module": "auction", "round": rnd}
            body.update({f"val{n}": v for n, v in enumerate(values, 1)})
            return self.save(form, body)
        if name == "pair":
            return self.pairs(form, slides)
        if name == "echo":
            return self.echo(form, slides)
        if name in TEXT_FORMS:
            module = "genium" if name.startswith("genium") else "sprint" if name.startswith("sprint") else name
            need = "open"
            rules = brain.RULES.get(module, brain.RULES["pref"])
            if name == "numbers":
                need = "number"
            elif name == "moment":
                need = {"L": "letter", "T": "true_false"}.get(entry, "open")
                rules += {"letter": " Ответ — выбор из вариантов A–D.", "true_false": " Ответ — правда или неправда."}.get(need, " Ответ открытый.")
            reveal_id = int(entry) if name == "reveal" and str(entry).isdigit() else 0
            if name == "reveal" and self.revealed.get(rnd, form["key"]) != form["key"]:
                return  # one attempt per riddle: changeable while its clue is open, final once the next clue comes
            got = brain.fill(self.model, rules, need, slides, self.saved_text(form))
            answer = got["answer"].strip()
            self.record("answer", form=form["key"], **got)
            if not answer:
                return
            if name == "reveal" and not self.reveal_now(reveal_id, got["confidence"]):
                return self.record("reveal_wait", form=form["key"], clue=reveal_id, confidence=got["confidence"])
            bet = self.exchange_bet(rnd, got["confidence"]) if name == "exchange" else None
            if self.save(form, {"name": "entry", "module": module, "round": rnd, "value": answer,
                                "reveal_id": reveal_id, "bet": bet}) and name == "reveal":
                self.revealed[rnd] = form["key"]
            return
        self.record("form_unsupported", form=form["key"])

    def exchange_bet(self, rnd, confidence):
        """Биржа: of the bets this round has not used on other questions, the surer the answer, the bigger the bet."""
        used = []
        if self.site.team_id:
            held = self.site.read({"name": "entry", "module": "exchange", "round": rnd, "value": "", "reveal_id": 0, "bet": None})
            own = held[2] if len(held) > 2 else None
            used = [int(b) for b in held[3:] if str(b).isdigit() and b != own]
        free = [b for b in EXCHANGE_BETS if b not in used] or EXCHANGE_BETS
        return free[min(len(free) - 1, confidence * len(free) // 100)]

    def pairs(self, form, slides):
        if not self.site.team_id:
            return self.record("pairs_wait", form=form["key"], why="the lists come from the site only after login")
        rows = self.site.post({"team_id": self.site.team_id, "name": "pair_set", "pairs_text": ""})
        rows = [r for r in rows[1:] if isinstance(r, dict)] if rows[0] == "#SUCCESS#" else []
        if not rows:
            return self.record("pairs_failed", form=form["key"], reply=rows)
        letters, got = brain.pairs(self.model, rows, slides)
        self.record("answer", form=form["key"], rows=rows, letters=letters, items=got["items"], reason=got["reason"])
        self.save(form, {"name": "pair_set", "module": "pair", "round": 0, "pairs_text": "".join(letters)})

    def echo(self, form, slides):
        """Эхо: fifteen pictures, one answer each, all saved together."""
        if not self.tiles:
            return  # the pictures are still loading; they start this again
        points = brain.RULES["echo"].replace("{points}", str(self.site.config.get("calc.ECHO", "50")))  # the host sets it
        rules = self.talk.explained() if self.talk else None  # the round is new to everyone: she learns it by ear too
        slides = self.tiles + ([rules] if rules else []) + slides
        got = brain.fill(self.model, points, "echo", slides, self.saved_text(form))
        old = self.saved.get(form["key"], {}).get("answers") or [""] * 15
        answers = [i["answer"].strip() or o for i, o in zip(got["items"], old)]  # a blank never wipes a saved answer
        self.record("answer", form=form["key"], **got)
        if any(answers):
            self.save(form, {"name": "echo_set", "answers": answers})

    def reveal_now(self, clue, confidence):
        """Answer a riddle at this clue if sure enough, or at the last clue if the bet is worth more than nothing."""
        plus = [int(x) for x in self.site.config.get("calc.REVEAL_PLUS", "1000,700,300,200,100").split(",")]
        minus = [int(x) for x in self.site.config.get("calc.REVEAL_MINUS", "-500,-400,-300,-200,-100").split(",")]
        if not 1 <= clue <= len(plus):
            return False
        p = confidence / 100
        worth = p * plus[clue - 1] + (1 - p) * minus[clue - 1]
        return worth > 0 and (confidence >= self.args.reveal_at or clue == len(plus))

    def wager(self, form, entry, rnd, slides):
        if form["key"] in self.saved:
            return  # a wager is placed once
        value2 = value3 = 0
        if entry == "pref":
            value = self.args.pref_order
        elif entry == "auction":
            value = self.args.auction_bid
        elif entry == "moment":
            held = self.site.read({"name": "wager", "module": "moment", "round": rnd, "value": 0}) if self.site.team_id else []
            num = lambda i: int(held[i] or 0) if len(held) > i and str(held[i] or 0).lstrip("-").isdigit() else 0
            if self.site.config.get("config.SPLIT_MOMENT") == "YES":  # one stake per question, between a minimum and a maximum
                low, high = num(2), num(3)
                got = brain.fill(self.model, brain.RULES["moment"], "stake", slides)
                share = min(0.5, max(0.0, (got["confidence"] - self.args.stake_from) / 80))
                value = low + math.floor((high - low) * share / 100) * 100
                self.record("stake", form=form["key"], low=low, high=high, **got, value=value)
            else:  # all three stakes at once, which must add up to the team's points: spread evenly
                total = num(4)
                value2 = value3 = total // 3
                value = total - 2 * value2
                self.record("stake", form=form["key"], total=total, value=[value, value2, value3])
        else:
            return self.record("form_unsupported", form=form["key"])
        self.save(form, {"name": "wager", "module": entry, "round": rnd, "value": value, "value2": value2, "value3": value3})

    def saved_text(self, form):
        """What is saved in this form so far, as the answering model should see it; None if nothing."""
        held = self.saved.get(form["key"])
        if not held:
            return None
        if "val1" in held:
            return "; ".join(f"{n}: {held.get(f'val{n}') or '—'}" for n in range(1, 6))
        if "answers" in held:
            return "; ".join(f"{n}: {a or '—'}" for n, a in enumerate(held["answers"], 1))
        return str(held.get("value", ""))

    @staticmethod
    def parts(value):
        """A saved value as its questions, normalised: Выбор's five letter+double pairs, Аукцион's five answers,
        or one answer. Case, ё, punctuation and spacing do not count as a change."""
        def norm(v):
            return " ".join(re.sub(r"[^\w\s]", " ", str(v).lower().replace("ё", "е")).split())
        if "val1" in value:
            return [norm(value.get(f"val{n}", "")) for n in range(1, 6)]
        if "answers" in value:
            return [norm(a) for a in value["answers"]]
        v = value.get("value", value.get("pairs_text", ""))
        if isinstance(v, str) and len(v) == 10 and re.fullmatch(r"([A-DTF][01]){5}", v):
            return [v[i:i + 2] for i in range(0, 10, 2)]
        rest = {k: x for k, x in value.items() if k not in ("value", "pairs_text")}
        return [norm(v) + " " + norm(sorted(rest.items()))]

    def save(self, form, body):
        value = {k: v for k, v in body.items() if k not in ("name", "module", "round")}
        old = self.saved.get(form["key"])
        new_parts = self.parts(value)
        old_parts = self.parts(old) if old else [None] * len(new_parts)
        changed = [i for i, (a, b) in enumerate(zip(new_parts, old_parts)) if a != b]
        if old and not changed:
            return  # the same answer, perhaps reworded: not saved again
        if self.args.observe or not self.site.team_id or not self.submit:
            return self.record("would_save", form=form["key"], body=body)
        problem = self.out_of_rules(body)
        if problem:
            return self.record("refused", form=form["key"], body=body, why=problem)
        now = time.time()
        self.save_times = [t for t in self.save_times if now - t < 60]
        if any(self.saves.get((form["key"], i), 0) >= SAVES_PER_FORM for i in changed) or len(self.save_times) >= SAVES_PER_MINUTE:
            return self.record("refused", form=form["key"], body=body, why="too many saves")
        for i in changed:
            self.saves[(form["key"], i)] = self.saves.get((form["key"], i), 0) + 1
        self.save_times.append(now)
        with self.lock:
            if self.blocked or not self.form or self.form["key"] != form["key"]:
                return self.record("too_late", form=form["key"], body=body)
        wire = {k: v for k, v in body.items() if not (body["name"] == "pair_set" and k in ("module", "round"))}
        reply = self.site.echo_save(body["answers"]) if body["name"] == "echo_set" else self.site.save(wire)
        if reply[0] != "#SUCCESS#":
            return self.record("commit_failed", form=form["key"], body=body, reply=reply)
        self.saved[form["key"]] = value
        if body["name"] == "pair_set":  # read back the way the site's own page does
            held = self.site.post({"team_id": self.site.team_id, "name": "pair_set", "pairs_text": ""})
        elif body["name"] == "echo_set":
            held = self.site.echo_read()
        else:
            held = self.site.read({k: v for k, v in body.items() if k in ("name", "module", "round", "value", "reveal_id", "bet")})
        self.record("commit", form=form["key"], body=body, reply=reply, held=held)
        return True

    def out_of_rules(self, body):
        """Why this save breaks the game's rules or the agent's limits; None if it is fine."""
        name, value = body["name"], body.get("value")
        if name == "wager":
            module = body.get("module")
            if module == "pref" and value not in (4, 5, 6, 7):
                return "Преферанс order must be 4 to 7"
            if module == "auction" and not (isinstance(value, int) and 100 <= value <= self.args.auction_cap and value % 100 == 0):
                return f"Аукцион bid must be a multiple of 100 from 100 to {self.args.auction_cap}"
            if module == "moment" and not (isinstance(value, int) and value >= 0):
                return "Момент истины stake must be a whole number, not negative"
            if module not in ("pref", "auction", "moment"):
                return f"no wager of kind {module!r} is placed"
        if name == "entry":
            if body.get("module") == "exchange" and body.get("bet") not in EXCHANGE_BETS:
                return "Биржа bet must be one of " + ", ".join(map(str, EXCHANGE_BETS))
            if not isinstance(value, str) or not 0 < len(value) <= 200:
                return "an answer is 1 to 200 characters"
        if name in ("choice1", "choice2"):
            letters = "ABCD" if name == "choice1" else "TF"
            if len(value) != 10 or any(value[i] not in letters or value[i + 1] not in "01" for i in range(0, 10, 2)):
                return "Выбор is five answers, each a letter and a 0/1 double flag"
        if name == "pair_set" and not 0 < len(body.get("pairs_text", "")) <= 30:
            return "pairs are one letter per row"
        if name == "echo_set":
            answers = body.get("answers") or []
            if len(answers) != 15 or not any(answers) or any(not isinstance(a, str) or len(a) > 200 for a in answers):
                return "Эхо is fifteen answers of at most 200 characters, not all blank"
        return None

    # -- Zoom --------------------------------------------------------------------------------------

    def zoom(self):
        from drooze import zoom  # the Zoom client is driven only when asked: it needs Accessibility access

        args = self.args
        if args.meeting:
            # Zoom must hold nothing but this meeting: whatever it had open (another meeting, a preview, a rejoin
            # offer) is closed first, so pressing Join later can only ever join this one.
            subprocess.run(["osascript", "-e", 'tell application "zoom.us" to quit'], capture_output=True)
            for _ in range(20):
                if not zoom.pid():
                    break
                time.sleep(0.5)
            else:  # it asked before quitting (it was in a meeting): this Mac's Zoom is hers, so it is stopped
                subprocess.run(["pkill", "-x", "zoom.us"], capture_output=True)
                time.sleep(2)
            self.record("zoom_joining", host=args.zoom_host, meeting=args.meeting, test=args.test)
            zoom.join(args.zoom_host, args.meeting, args.name, args.passcode)
        waited = time.time()
        while zoom.state() not in ("main", "room"):
            if time.time() - waited > 1800:
                return self.record("zoom_not_admitted")
            time.sleep(2)
            zoom.pass_preview()
            zoom.accept_prompts()
        self.record("zoom_joined", name=args.name)
        time.sleep(3)
        if args.banter:  # her speech is played into the microphone Zoom listens to; the toolbar may not be ready yet
            for attempt in range(3):
                try:
                    done = zoom.set_audio_devices()
                except Exception as e:  # the menu redrew under us
                    logging.warning("zoom: audio devices: %s", e)
                    done = False
                if done:
                    self.record("audio_devices_set", attempt=attempt + 1)
                    break
                time.sleep(4)
            else:
                self.record("audio_devices_not_set")
        self.record("muted", ok=zoom.set_muted(True))
        if args.camera:  # her looping portrait from OBS Virtual Camera, which Zoom must have as its camera
            from drooze import ax

            started = [ax.press(b) for b in ax.find(zoom.pid(), "Start video", role="AXButton")[:1]]
            self.record("camera", started=bool(started))
        introduced, where, tries = not args.chat_intro, None, 0
        while True:
            time.sleep(2)
            try:
                zoom.accept_prompts()
                now = zoom.state()
                if now != where:
                    self.record("zoom", was=where, now=now)
                    where = now
                    if self.talk:
                        self.talk.zoom_where = now
                if self.recorder:  # before the first form opens, and after the game: not the game itself (ЧГК mode: all of it)
                    want = now in ("main", "room") and (self.args.chgk or not self.played or self.over is not None)
                    if want and not self.recorder.proc:
                        self.record("recording", file=self.recorder.start("after" if self.played else "before"))
                    elif not want and self.recorder.proc:
                        self.record("recording_stopped", file=self.recorder.stop())
                if not introduced and now == "main":  # the host is not reachable from a breakout room
                    tries += 1
                    intro = (CHAT_INTRO_CHGK.replace("{reasoning}", CHGK_REASONING[self.args.reason_aloud])
                             .replace("{answers}", CHGK_ANSWERS[self.args.written]) if self.args.chgk else CHAT_INTRO)
                    if self.args.team_name:  # a request for this game only, passed on the command line
                        intro += f" Если можно, назовите, пожалуйста, мою команду «{self.args.team_name}»."
                    sent = zoom.chat(intro)
                    introduced = sent or tries >= 5  # the participants list may not be filled in yet
                    self.record("chat_intro", sent=sent, attempt=tries)
            except Exception as e:  # the client redraws its windows under us
                logging.warning("zoom: %s", e)


def parser():
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--observe", action="store_true", help="never save anything to the site; only log answers")
    p.add_argument("--chgk", action="store_true",
                   help="a ЧГК game read aloud in the call, no site: reason aloud, answer when called (implies --banter)")
    p.add_argument("--reason-aloud", action="store_true",
                   help="with --chgk: read her reasoning out during the minute (default: she thinks silently)")
    p.add_argument("--slides", action="store_true",
                   help="with --chgk: the host shows questions on a shared screen; send it with each question")
    p.add_argument("--written", action="store_true",
                   help="with --chgk: never say answers or reasoning aloud; send each answer in private chat before the "
                        "minute is over (games where other teams hear the call)")
    p.add_argument("--classic", action="store_true",
                   help="with --chgk: sport ЧГК rules (a word in the question cannot be the answer or part of it)")
    p.add_argument("--answer-to", default=None,
                   help="with --chgk: display name to send answers to in private chat (default: the meeting's host)")
    p.add_argument("--zoom", action="store_true", help="drive the Zoom client: accept breakout rooms, stay muted")
    p.add_argument("--zoom-host", help="host of the meeting link, such as us02web.zoom.us; default: ZOOM_HOST from .env")
    p.add_argument("--meeting", help="meeting ID to join (implies --zoom); default: ZOOM_MEETING from .env when --zoom is given")
    p.add_argument("--passcode", default=None, help="default: ZOOM_PASSCODE from .env")
    p.add_argument("--test", action="store_true",
                   help="use the test meeting (ZOOM_TEST_HOST, ZOOM_TEST_MEETING, ZOOM_TEST_PASSCODE), never the game's")
    p.add_argument("--name", default="Сыроежкина", help="Zoom display name (default: %(default)s)")
    p.add_argument("--chat-intro", action="store_true", help="introduce itself to the host by private Zoom chat")
    p.add_argument("--record", action="store_true",
                   help="video of the Zoom window and call sound before the first form and after the game; in ЧГК mode, all of it (ask the host first)")
    p.add_argument("--team-name", help="with --chat-intro, ask the host to give her team this name (one game's request)")
    p.add_argument("--camera", action="store_true",
                   help="turn on Zoom's video once in (start OBS first: evening/make_avatar.py prints the command)")
    p.add_argument("--listen", action="store_true", help="hear the call (the capture service in capture/) for what the host says aloud")
    p.add_argument("--transcribe", action="store_true",
                   help="with --listen: transcribe the call on this Mac (macOS 26) and send the listener text, not sound")
    p.add_argument("--banter", action="store_true", help="speak the introduction and banter while people wait (implies --listen and --zoom)")
    p.add_argument("--banter-every", type=int, default=5,
                   help="seconds between her replies at least; she speaks only when spoken to (default: %(default)s)")
    p.add_argument("--capture", default="http://127.0.0.1:8765", help="capture service, capture/ (default: %(default)s)")
    p.add_argument("--double-at", type=int, default=80, help="Выбор: double a question at this confidence (default: %(default)s)")
    p.add_argument("--pref-order", type=int, default=5, help="Преферанс: how many right answers to order, 4-7 (default: %(default)s)")
    p.add_argument("--auction-bid", type=int, default=100, help="Аукцион: bid per theme (default: %(default)s)")
    p.add_argument("--auction-cap", type=int, default=500, help="Аукцион: the largest bid ever sent (default: %(default)s)")
    p.add_argument("--reveal-at", type=int, default=80, help="Разоблачение: answer before the last clue at this confidence (default: %(default)s)")
    p.add_argument("--stake-from", type=int, default=60,
                   help="Момент истины: stake above the minimum only from this confidence, at most half the range (default: %(default)s)")
    return p


def main():
    args = parser().parse_args()

    load_dotenv(os.path.join(ROOT, ".env"))
    if args.written and args.reason_aloud:
        raise SystemExit("--written: she says nothing aloud, so --reason-aloud cannot go with it")
    if args.chgk:
        args.banter = True
    if args.banter:
        args.listen = args.zoom = True
    # A test never falls back to the game's meeting: its settings come only from the ZOOM_TEST_ names.
    prefix = "ZOOM_TEST_" if args.test else "ZOOM_"
    args.passcode = args.passcode or os.environ.get(prefix + "PASSCODE")
    args.zoom_host = args.zoom_host or os.environ.get(prefix + "HOST") or "zoom.us"
    if args.zoom:
        args.meeting = args.meeting or os.environ.get(prefix + "MEETING")
        if args.test and (not args.meeting or args.meeting == os.environ.get("ZOOM_MEETING")):
            raise SystemExit("--test needs ZOOM_TEST_MEETING in .env, different from the game's ZOOM_MEETING")
    day = os.path.join(ROOT, "games", datetime.date.today().isoformat() + "-evening")
    os.makedirs(day, exist_ok=True)
    logging.basicConfig(format="%(asctime)s %(message)s", level=logging.INFO,
                        handlers=[logging.StreamHandler(), logging.FileHandler(os.path.join(day, "evening.log"))])
    game = Game(args, day)
    if args.record:
        import atexit

        from .record import Recorder

        game.recorder = Recorder(day, args.capture)
        atexit.register(game.recorder.stop)
    if args.listen:
        from .talk import Talk

        game.talk = Talk(game, args.capture, args.banter_every, args.transcribe)
        threading.Thread(target=game.talk.listen, daemon=True).start()
        if args.banter:
            threading.Thread(target=game.talk.talk, daemon=True).start()
    if args.zoom or args.meeting:
        threading.Thread(target=game.zoom, daemon=True).start()
    if args.chgk:  # no site at all: no login, no connection
        from .chgk import Chgk

        game.record("started", mode="chgk", reason_aloud=args.reason_aloud, slides=args.slides, transcribe=args.transcribe,
                    record=args.record, written=args.written, classic=args.classic, answer_to=args.answer_to)
        threading.Thread(target=Chgk(game, game.talk).listen, daemon=True).start()
        while True:
            time.sleep(60)
    threading.Thread(target=game.watch_login, daemon=True).start()
    threading.Thread(target=game.work, daemon=True).start()
    game.site.connect()
    game.record("started", observe=args.observe, config={k: v for k, v in game.site.config.items() if k.startswith(("config.TYPE", "calc.", "GAME"))})
    game.site.keep_connected()  # never returns: a dropped or kicked connection is made again


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
