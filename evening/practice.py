"""A practice session between games: past questions with known answers, answered again through her real answer
path (brain.fill, the round's rules, the same models), several times each, and graded.

    .venv/bin/python -m evening.practice games/2026-12-08-evening games/2026-12-06 [--runs 3]
        [--associations FILE] [--label NAME]

Each game directory needs a key.json (evening.calibrate's format; a past Др. Уз game keys its questions
"HH:MM #n", the time and number its log gives them). Only keyed questions are asked:
- «Вечерний Зум» (an events.jsonl with forms): each form sees the slides pushed from when it first opened to its
  last save, without answer slides and without what the host said aloud;
- Др. Уз (an events.jsonl with question events): each question is one text slide, asked as an open or
  true/false question.
--associations swaps in another associations file (to compare a draft with evening/prompts/associations.md).
Results go to games/practice-<time>[-label]/results.jsonl, with a summary printed. Reads local logs only.
"""

import argparse
import json
import os
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from evening import brain
from evening.calibrate import load, norm, right

ITEMS = ("choice1", "choice2", "auction")  # forms of five answers
LEAD = 30
QUIZ = "«Что? Где? Когда?»: вопрос ведущего, ответ сдаётся один раз."


def seconds(stamp):
    h, m, sec = stamp[11:19].split(":")
    return int(h) * 3600 + int(m) * 60 + int(sec)


def image(game, path):
    if not path:
        return None
    full = os.path.join(game, "slides", os.path.basename(path))
    if not os.path.exists(full):
        return None
    data = open(full, "rb").read()
    return ("image/png" if data[:8] == b"\x89PNG\r\n\x1a\n" else "image/gif" if data[:3] == b"GIF" else "image/jpeg", data)


def slide(text, title="", img=None):
    return {"top_title": "", "title": title, "text": text, "image": img}


def evening_questions(game, events, key):
    """Graded forms of a «Вечерний Зум» game: (id, rules, need, slides, key, question index or None).

    A verdict in the key (true: her answer was right) becomes her answer on the night as the key; a false verdict
    says only what the answer is not, so that question is left out."""
    night = load(game)[0]
    opened, saved, shown, at = {}, {}, [], []
    for e in events:
        if e["event"] == "form" and e.get("key"):
            # a slide pushed up to LEAD seconds before the form opened belongs to it (the question comes first)
            lead = len(shown)
            while lead and seconds(e["at"]) - at[lead - 1] <= LEAD:
                lead -= 1
            opened.setdefault(e["key"], lead)
        elif e["event"] in ("commit", "would_save"):
            saved[e["form"]] = len(shown)
        elif e["event"] == "slide" and not (e.get("key") or "").endswith("_answer"):
            shown.append(slide(e.get("text") or "", e.get("title") or "", image(game, e.get("image"))))
            shown[-1]["key"] = e.get("key") or ""
            at.append(seconds(e["at"]))

    def unique(seen):  # a slide pushed again is one slide, where it was first shown
        return list({s["key"]: s for s in seen}.values())

    def resolve(k, answer):
        return (answer or None) if k is True else None if k is False else k

    out = []
    for form, k in key.items():
        if k is None:
            continue
        name, entry, rnd = (form.split(":") + ["", ""])[:3]
        if name == "reveal":  # keyed by riddle: every clue of it, up to the last one shown
            clues = unique([x for x in shown if x["key"].startswith(f"I{rnd}-")])  # the site keys a riddle's clues I<riddle>-<clue>
            if clues and not isinstance(k, bool):
                out.append((form, brain.RULES["reveal"], "open", clues, k, None))
            continue
        if form not in opened:
            continue
        seen = unique(shown[opened[form]:saved.get(form, len(shown))])
        if name in ITEMS:
            items = night.get(form, {}).get("items", [{}] * 5)
            for i, kk in enumerate(k):
                kk = resolve(kk, items[i].get("answer"))
                if kk is not None:
                    out.append((f"{form}#{i + 1}", brain.RULES[name], name, seen, kk, i))
            continue
        k = resolve(k, night.get(form, {}).get("answer"))
        if k is None:
            continue
        if name == "moment":
            need = {"L": "letter", "T": "true_false"}.get(entry, "open")
            out.append((form, brain.RULES["moment"], need, seen, k, None))
        else:
            out.append((form, brain.RULES.get(name, brain.RULES["pref"]), "open", seen, k, None))
    return out


def chgk_questions(events, key):
    """Keyed questions of a Др. Уз game, as one text slide each."""
    out, done = [], set()
    for e in events:
        if e["event"] != "question" or not e.get("complete"):
            continue
        tag = f"{e['at'][11:16]} #{e['n']}"
        if tag in key and tag not in done:
            done.add(tag)
            need = "true_false" if e.get("kind") == "true_false" else "open"
            out.append((tag, QUIZ, need, [slide(e["text"])], key[tag], None))
    return out


def graded(answer, k, need):
    if need == "true_false":  # «правда» is inside «неправда»: compare whole words
        return norm(answer) == norm(k)
    return right(answer, k)


def ask(model, q):
    qid, rules, need, slides, k, index = q
    got = brain.fill(model, rules, need, slides)
    if index is not None:
        it = got["items"][index]
        answer, confidence = it.get("answer", ""), it.get("confidence", 0)
    else:
        answer, confidence = got.get("answer", ""), got.get("confidence", 0)
    return {"q": qid, "answer": answer, "confidence": confidence, "right": graded(answer, k, need),
            "reason": got.get("reason", ""), "rung": got.get("_rung")}


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("games", nargs="+")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--associations", help="answer with this associations file instead of the committed one")
    p.add_argument("--label", default="")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--list", action="store_true", help="list the questions and the slides each would see; ask nothing")
    args = p.parse_args()
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    if args.associations:
        brain.ASSOCIATIONS = "\n".join(l for l in open(args.associations).read().splitlines() if not l.startswith("#")).strip()

    questions = []
    for game in args.games:
        game = game.rstrip("/")
        events = [json.loads(line) for line in open(os.path.join(game, "events.jsonl"))]
        key = json.load(open(os.path.join(game, "key.json")))
        chgk = any(e["event"] == "question" for e in events)
        got = chgk_questions(events, key) if chgk else evening_questions(game, events, key)
        questions += [(f"{os.path.basename(game)} {q[0]}",) + q[1:] for q in got]

    if args.list:
        for qid, _, need, slides, k, _ in questions:
            print(qid, need, [s.get("key") or s["text"][:40] for s in slides], "->", k)
        return
    out = os.path.join("games", f"practice-{time.strftime('%Y%m%d-%H%M%S')}" + (f"-{args.label}" if args.label else ""))
    os.makedirs(out)
    model = brain.Waterfall()
    with ThreadPoolExecutor(args.workers) as pool:
        results = list(pool.map(lambda q: ask(model, q), [q for q in questions for _ in range(args.runs)]))
    with open(os.path.join(out, "results.jsonl"), "w") as f:
        for r in results:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")

    by = defaultdict(list)
    for r in results:
        by[r["q"]].append(r)
    total = n = conf = 0
    print(f"{'question':<42}{'right':>7}{'conf':>6}  answers")
    for qid, rs in by.items():
        ok = sum(r["right"] is True for r in rs)
        total, n, conf = total + ok, n + len(rs), conf + sum(r["confidence"] for r in rs)
        answers = " | ".join(sorted({re.sub(r"\s+", " ", str(r["answer"]))[:30] for r in rs}))
        print(f"{qid[:41]:<42}{ok:>4}/{len(rs)}{sum(r['confidence'] for r in rs) / len(rs):>6.0f}  {answers}")
    print(f"\n{len(by)} questions x {args.runs}: {total}/{n} right ({total / max(n, 1):.0%}), mean confidence {conf / max(n, 1):.0f}")
    right_conf = [r["confidence"] for r in results if r["right"]]
    wrong_conf = [r["confidence"] for r in results if r["right"] is False]
    if right_conf and wrong_conf:
        print(f"mean confidence when right {sum(right_conf) / len(right_conf):.0f}, when wrong {sum(wrong_conf) / len(wrong_conf):.0f}")
    print(f"results: {out}/results.jsonl")


if __name__ == "__main__":
    main()
