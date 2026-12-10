"""What other bet policies would have scored in one game, next to what hers did: Выбор doubles, the
Преферанс order and the Момент истины split.

    .venv/bin/python -m evening.bets games/2026-12-08-evening

Grades her saved answers against <game>/key.json as evening.calibrate does, and scores them with the
site's scoring config (the calc.* values in the log's `started` event). An answer the key does not grade
can go either way, so each policy is scored as a range: all ungraded answers wrong .. all right.

Not scored: the Аукцион bid, whose multiplier depends on the other teams' bids, and Разоблачение, which
already answers on expected value. Reads local logs only.
"""

import json
import os
import sys
from math import comb

from evening.calibrate import load, right

DOUBLE_AT = [50, 60, 70, 80, 90, 101]  # 101: never double


def config(game):
    with open(os.path.join(game, "events.jsonl")) as f:
        for line in f:
            e = json.loads(line)
            if e["event"] == "started" and e.get("config"):
                return e["config"]
    return {}


def stakes(game):
    """form -> the wager body behind its last successful save."""
    out = {}
    with open(os.path.join(game, "events.jsonl")) as f:
        for line in f:
            e = json.loads(line)
            if e["event"] in ("commit", "would_save") and e["form"].startswith("wager:"):
                out[e["form"]] = e["body"]
    return out


def span(outcomes):
    """outcomes: [(points if right, points if wrong, graded: True/False/None)] -> (low, high)."""
    lo = hi = 0
    for if_right, if_wrong, ok in outcomes:
        lo += if_right if ok else if_wrong if ok is False else min(if_right, if_wrong)
        hi += if_right if ok else if_wrong if ok is False else max(if_right, if_wrong)
    return lo, hi


def show(lo, hi):
    return f"{lo}" if lo == hi else f"{lo}..{hi}"


def choice(answers, key):
    """Выбор: 100 for a right answer, nothing for a wrong one; doubled, 200 and -100."""
    items = []
    for form in sorted(f for f in answers if f.startswith("choice")):
        k = key.get(form) or [None] * 5
        items += [(i.get("confidence", 0), right(i.get("answer", ""), kk)) for i, kk in zip(answers[form]["items"], k)]
    print(f"Выбор: {len(items)} questions, {sum(ok is not None for _, ok in items)} graded")
    for at in DOUBLE_AT:
        lo, hi = span([(200, -100, ok) if c >= at else (100, 0, ok) for c, ok in items])
        label = "never" if at > 100 else f">= {at}"
        print(f"  double at {label:<6} {sum(c >= at for c, _ in items):>2} doubled  {show(lo, hi):>12}")


def pref(answers, key, cfg, bodies):
    """Преферанс: 100 a right answer; the order's bonus if met, else a penalty per missing answer."""
    bonus = [int(x) for x in cfg.get("calc.PREF", "0,0,200,500,1000,2000,4000").split(",")]  # by order, from 1
    minus, plus = int(cfg.get("calc.PREF_MINUS", -150)), int(cfg.get("calc.PREF_PLUS", 100))
    graded = [right(answers[f].get("answer", ""), key.get(f)) for f in answers if f.startswith("pref:")]
    known, unknown = sum(ok is True for ok in graded), sum(ok is None for ok in graded)
    placed = next((b["value"] for f, b in bodies.items() if f.startswith("wager:pref")), None)
    print(f"Преферанс: {len(graded)} answers, {known} right, {unknown} ungraded; ordered {placed}")
    for order in range(4, 8):
        scores = [plus * n + (bonus[order - 1] if n >= order else minus * (order - n)) for n in range(known, known + unknown + 1)]
        print(f"  order {order}{' (hers)' if order == placed else '':<7} {show(min(scores), max(scores)):>12}")
    print("  expected points by order, if each answer is right with probability p:")
    for p in (0.6, 0.7, 0.8, 0.9):
        ev = {order: sum(comb(7, n) * p ** n * (1 - p) ** (7 - n) * (plus * n + (bonus[order - 1] if n >= order else minus * (order - n)))
                         for n in range(8)) for order in range(4, 8)}
        print(f"    p {p:.1f}: " + "  ".join(f"{o}: {v:.0f}" for o, v in ev.items()) + f"   best {max(ev, key=ev.get)}")


def moment(answers, key, bodies):
    """Момент истины: each stake won if right, lost if wrong; the three stakes add up to the team's points."""
    body = next((b for f, b in bodies.items() if f.startswith("wager:moment")), None)
    if not body:
        return
    placed = [body.get("value", 0), body.get("value2", 0), body.get("value3", 0)]
    total = sum(placed)
    by_question = {}
    for f, a in answers.items():
        if f.startswith("moment:"):  # moment:<type>:<question>
            by_question[int(f.rsplit(":", 1)[1])] = right(a.get("answer", ""), key.get(f))
    oks = [by_question.get(q) for q in (1, 2, 3)]
    print(f"Момент истины: {total} staked, graded {oks}")
    policies = [("hers", placed)] + [(f"all on {q + 1}", [total if i == q else 0 for i in range(3)]) for q in range(3)]
    for name, split in policies:
        lo, hi = span([(s, -s, ok) for s, ok in zip(split, oks)])
        print(f"  {name:<10} {'/'.join(map(str, split)):<16} {show(lo, hi):>12}")


def main(game):
    answers, _, _, key = load(game)
    cfg, bodies = config(game), stakes(game)
    choice(answers, key)
    pref(answers, key, cfg, bodies)
    moment(answers, key, bodies)


if __name__ == "__main__":
    main(sys.argv[1])
