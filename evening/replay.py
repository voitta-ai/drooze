"""Replay a recorded evening game through the agent's own answer path, in real time, with every call logged.

    .venv/bin/python -m evening.replay games/2026-12-08-evening --from 17:21 --to 17:41 [agent flags...]

The real Game runs: slide selection, new questions, the save checks and caps, the Разоблачение lock. It is fed
what the log recorded, at the times it was recorded: the slides (from the log and its slides/), the forms that
opened and closed, blocks, the trophy page, and the host's remarks as the listener heard them. The site is a
stub that never touches the network: saves succeed and are logged as commits, Пары gets the lists it was
given on the night. No Zoom, no voice, no listener, nothing written to games/world.md.

Output goes to a new directory, <game>-replay-<time>/, never into the recorded log. Besides the agent's own
events it logs each fill (with the keys of the slides shown, so it can be checked that no answer slide
reached the model) and each model call (rung, seconds). At the end it prints, per form, the answer saved on
the night and the answer saved in the replay. Agent flags (--double-at, --reveal-at, ...) are the agent's.
"""

import argparse
import datetime
import json
import logging
import os
import threading
import time

from . import brain
from .__main__ import Game, parser
from .talk import Talk

TAIL = 60  # seconds to wait after the last event, for answers in progress


def mime(data):
    return "image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/gif" if data[:3] == b"GIF" else "image/jpeg"


class Stub:
    """The site, from the log: no network."""

    def __init__(self, events, src):
        self.team_id, self.team_name = 1, "replay"
        self.config = next((e.get("config") or {} for e in events if e["event"] == "started" and e.get("config")), {})
        self.slides = {}
        for e in events:
            if e["event"] == "slide":
                image = None
                if e.get("image"):
                    path = os.path.join(src, "slides", os.path.basename(e["image"]))
                    if os.path.exists(path):
                        data = open(path, "rb").read()
                        image = (mime(data), data)
                self.slides[(str(e["page"]), e.get("key") or "")] = {
                    "kind": "image" if image else "text", "text": e.get("text") or "", "title": e.get("title") or "",
                    "top_title": e.get("top_title") or "", "page_key": e.get("key") or "", "image": image}
        self.rows = next((e["rows"] for e in events if e["event"] == "answer" and e.get("rows")), [])
        # what the site held when a wager was read on the night (the moment stake reads the team's points from it)
        self.held = {(e["body"].get("module"), str(e["body"].get("round"))): e["held"] for e in events
                     if e["event"] == "commit" and e.get("held") and (e.get("body") or {}).get("name") == "wager"}

    def slide(self, page, key):
        return self.slides[(str(page), key or "")]

    def post(self, body):
        if body.get("name") == "pair_set" and not body.get("pairs_text"):
            return ["#SUCCESS#"] + self.rows
        return ["#SUCCESS#"]

    def save(self, body):
        return ["#SUCCESS#"]

    def read(self, body):
        return self.held.get((body.get("module"), str(body.get("round"))), ["#SUCCESS#", body.get("value")])


class Replay(Game):
    def fill(self, form, slides):
        keys = [s.get("page_key", "") for s in slides]
        self.record("replay_fill", form=form["key"], slides=keys, answer_slides=[k for k in keys if k.endswith("_answer")])
        return super().fill(form, slides)


def timeline(events, start, end):
    """(seconds after start, what happens) for the recorded events between start and end (HH:MM). The form and
    block in force at start come first, so a window can begin while a form is open."""
    out, push, form, block = [], None, None, None
    for e in events:
        at = e["at"][11:16]
        if at < start:
            if e["event"] == "form":
                form = e
            elif e["event"] == "block":
                block = e
            continue
        if form or block:
            t = datetime.datetime.fromisoformat(e["at"]).timestamp()
            if form:
                out.append((t, "site", {"type": "answer", "name": form.get("name") or "none", "entry": form.get("entry"),
                                        "round": form.get("round")}))
            if block:
                out.append((t, "site", {"type": "block", "block": block["block"]}))
            form = block = None
        if at >= end:
            continue
        t = datetime.datetime.fromisoformat(e["at"]).timestamp()
        kind = e["event"]
        if kind == "slide":  # slides recorded in the same second came from one push
            if push and push[0] == t:
                push[1].append((e["page"], e.get("key")))
                continue
            push = (t, [(e["page"], e.get("key"))])
            out.append((t, "push", push[1]))
        elif kind == "form":
            msg = {"type": "answer", "name": e.get("name") or "none", "entry": e.get("entry"), "round": e.get("round")}
            out.append((t, "site", msg))
        elif kind == "block":
            out.append((t, "site", {"type": "block", "block": e["block"]}))
        elif kind == "page" and e.get("name") == "trophy":
            out.append((t, "site", {"type": "page", "name": "trophy"}))
        elif kind == "heard" and (e.get("host_said") or "").strip():
            out.append((t, "said", e["host_said"].strip()))
    t0 = out[0][0] if out else 0
    return [(t - t0, what, x) for t, what, x in out]


def push_message(pages):
    if len(pages) == 1:
        return {"type": "page", "name": "single", "id": pages[0][0], "page_key": pages[0][1]}
    msg = {"type": "page", "name": "multi"}
    for i, (page, key) in enumerate(pages[:6], 1):
        msg[f"id{i}"], msg[f"key{i}"] = page, key
    return msg


def saved_values(path):
    """form -> the value last saved (commit) in a log."""
    out = {}
    for line in open(path):
        e = json.loads(line)
        if e["event"] == "commit":
            b = e["body"]
            vals = [b[k] for k in ("val1", "val2", "val3", "val4", "val5") if k in b]
            out[e["form"]] = b.get("value") if "value" in b else b.get("pairs_text") if "pairs_text" in b else " | ".join(vals)
    return out


def main():
    rp = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    rp.add_argument("game", help="a recorded game directory, games/<date>-evening")
    rp.add_argument("--from", dest="start", default="00:00", help="replay events from this time, HH:MM as logged")
    rp.add_argument("--to", dest="end", default="99:99", help="and before this one")
    ours, rest = rp.parse_known_args()
    args = parser().parse_args(rest)
    args.observe = False  # saves go to the stub, so the save checks and caps run as on the night

    src = ours.game.rstrip("/")
    events = [json.loads(line) for line in open(os.path.join(src, "events.jsonl"))]
    day = f"{src}-replay-{time.strftime('%Y%m%d-%H%M%S')}"
    os.makedirs(day)
    logging.basicConfig(format="%(asctime)s %(message)s", level=logging.INFO,
                        handlers=[logging.StreamHandler(), logging.FileHandler(os.path.join(day, "evening.log"))])

    game = Replay(args, day)
    game.site = Stub(events, src)
    talk = Talk.__new__(Talk)  # only its memory of the host's remarks: no ears, no voice
    talk.heard = []
    talk.rules = []
    game.talk = talk

    ask = game.model.ask

    def logged_ask(text, images, response_format):
        started = time.time()
        try:
            got = ask(text, images, response_format)
            game.record("replay_call", rung=got.get("_rung"), seconds=got.get("_seconds"), chars=len(text), images=len(images))
            return got
        except Exception as e:
            game.record("replay_call", error=str(e)[:300], seconds=round(time.time() - started, 1), chars=len(text))
            raise

    game.model.ask = logged_ask

    plan = timeline(events, ours.start, ours.end)
    if not plan:
        raise SystemExit(f"nothing recorded in {src} between {ours.start} and {ours.end}")
    game.record("replay_started", source=src, start=ours.start, end=ours.end, events=len(plan),
                minutes=round(plan[-1][0] / 60, 1), rungs=brain.Waterfall().rungs)
    print(f"replaying {len(plan)} events, {plan[-1][0] / 60:.0f} min, into {day}", flush=True)
    threading.Thread(target=game.work, daemon=True).start()
    begin = time.time()
    for offset, what, x in plan:
        time.sleep(max(0.0, begin + offset - time.time()))
        if what == "push":
            game.on_event(push_message(x))
        elif what == "site":
            game.on_event(x)
        elif talk.note(x):
            game.dirty.set()
    time.sleep(TAIL)
    game.record("replay_done")

    night, replay = saved_values(os.path.join(src, "events.jsonl")), saved_values(os.path.join(day, "events.jsonl"))
    forms = [f for f in dict.fromkeys(list(replay) + [f for f in night if f in replay or f.split(":")[0] in {r.split(":")[0] for r in replay}])]
    print(f"\n{'form':<16} {'saved on the night':<45} saved in the replay")
    for f in forms:
        print(f"{f:<16} {str(night.get(f, '—'))[:44]:<45} {str(replay.get(f, '—'))[:60]}")
    leaks = sum(1 for line in open(os.path.join(day, "events.jsonl")) if '"replay_fill"' in line and '"answer_slides": []' not in line)
    print(f"\nfills that were shown an answer slide: {leaks}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        pass
