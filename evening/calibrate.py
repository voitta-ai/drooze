"""How well her confidence matched being right: accuracy by confidence band, per round, for one game.

    .venv/bin/python -m evening.calibrate games/2026-12-08-evening

Reads <game>/events.jsonl (for each form, the answer behind its last successful save, with its
confidence: what the site held, or with --observe would have, not later re-fills or late answers) and grades it against
<game>/key.json, filled in by hand. The answer slides the site pushed (keys ending _answer) and the
answers the host announced aloud, as the listener heard them, are printed as hints for filling it in, not
used to grade: «Пишущая машинка» against «о печатных машинках» takes a person. Keyed by form, as in the log:
    {"pref::4": "печатная машинка|пишущая машинка",   # accepted answers, | between them
     "pref::2": true,                                   # or a verdict: was her answer right
     "choice1::1": ["C", "D", "A", "B", "C"],           # one per question in Выбор and Аукцион
     "auction::1": [true, false, null, true, true],     # null: not graded
     "reveal::2": "Замочная скважина"}                  # Разоблачение by riddle: every clue's form
Answers not in either are counted as ungraded. Reads local logs only.
"""

import json
import os
import re
import sys
from collections import defaultdict

BANDS = [(0, 49), (50, 69), (70, 89), (90, 100)]


def norm(s):
    return " ".join(re.sub(r"[^\w\s]", " ", str(s).lower().replace("ё", "е")).split())


def right(answer, key):
    """True or False if it can be told, None if not."""
    if key is None:
        return None
    if isinstance(key, bool):
        return key
    a = norm(answer)
    if not a:
        return None
    return any(k and (k == a or k in a or a in k) for k in (norm(x) for x in str(key).split("|")))


def round_of(form):
    name = form.split(":")[0]
    return None if name in ("wager", "sprint_final_tab") else name  # wagers are not answers; sprint_final_tab was pre-game


def load(game):
    """(answers, slides, hints, key): the answer behind each form's last save, the answer slides, the host's
    announced answers, and key.json."""
    answers, slides, latest, hints = {}, {}, {}, []
    with open(os.path.join(game, "events.jsonl")) as f:
        for line in f:
            e = json.loads(line)
            if e["event"] == "answer":
                latest[e["form"]] = e
            elif e["event"] in ("commit", "would_save") and e["form"] in latest:  # would_save: with --observe
                answers[e["form"]] = latest[e["form"]]  # a save follows the answer it carries
            elif e["event"] == "heard" and (e.get("announced") or "").strip():
                hints.append(f"host at {e['at'][11:16]}: {e['announced'].strip()}")
            elif e["event"] == "slide" and (e.get("key") or "").endswith("_answer"):
                slides[e["key"][:-len("_answer")]] = " ".join(x for x in (e.get("title"), e.get("text")) if x)
    path = os.path.join(game, "key.json")
    return answers, slides, hints, json.load(open(path)) if os.path.exists(path) else {}


def main(game):
    answers, slides, hints, key = load(game)
    for page, text in slides.items():
        print(f"answer slide {page}: {text}")
    for hint in hints:
        print(hint)

    graded = defaultdict(lambda: defaultdict(lambda: [0, 0, 0]))  # round -> band -> [n, right, confidence sum]
    ungraded = defaultdict(int)
    reveal_done = set()
    for form, a in answers.items():
        rnd = round_of(form)
        if rnd is None:
            continue
        if rnd == "reveal":  # one answer per riddle: the last clue's answer stands
            riddle = form.rsplit(":", 1)[-1]
            if riddle in reveal_done:
                continue
            later = [f for f in answers if f.startswith("reveal:") and f.rsplit(":", 1)[-1] == riddle]
            form, a = max(((f, answers[f]) for f in later), key=lambda x: int(x[0].split(":")[1] or 0))
            reveal_done.add(riddle)
            k = key.get(f"reveal::{riddle}", key.get(form))
            pairs = [(a.get("answer", ""), a.get("confidence", 0), k)]
        elif "items" in a:
            k = key.get(form) or [None] * 5
            pairs = [(i.get("answer", ""), i.get("confidence", 0), kk) for i, kk in zip(a["items"], k)]
        else:
            pairs = [(a.get("answer", ""), a.get("confidence", 0), key.get(form))]
        for answer, confidence, k in pairs:
            ok = right(answer, k)
            if ok is None:
                ungraded[rnd] += 1
                continue
            band = next(b for b in BANDS if b[0] <= confidence <= b[1])
            cell = graded[rnd][band]
            cell[0] += 1
            cell[1] += ok
            cell[2] += confidence

    print(f"{'round':<10}{'band':>10}{'n':>5}{'right':>7}{'accuracy':>10}{'mean conf':>11}")
    for rnd in sorted(set(graded) | set(ungraded)):
        for band in BANDS:
            n, ok, conf = graded[rnd][band]
            if n:
                print(f"{rnd:<10}{f'{band[0]}-{band[1]}':>10}{n:>5}{ok:>7}{ok / n:>10.0%}{conf / n:>10.0f}%")
        if ungraded[rnd]:
            print(f"{rnd:<10}{'ungraded':>10}{ungraded[rnd]:>5}")


if __name__ == "__main__":
    main(sys.argv[1])
