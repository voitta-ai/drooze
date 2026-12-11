"""Which techniques in associations.md pull their weight: each one left out, on the questions it targets.

    .venv/bin/python -m evening.ablate SET.jsonl [SET.jsonl ...] [--runs 4] [--workers 10] [--only 2 5]

1. Tag. Each question (text, authors' answer and comment) goes to the judge's model with the numbered techniques:
   which one or two decide it? A "which word did we change" question is tagged with the
   technique for it by its wording. Tags are made before any answer is seen and kept in tags.json.
2. Answer. The full guidance answers every tagged question; for each technique, the guidance without that one
   line answers the questions tagged with it. Same runs for both, so each question is compared with itself.
3. Rule, fixed before the run: per question, d = right with the full guidance - right without the technique.
   The technique helps if the sum of d is positive and a two-sided sign test over the questions where d != 0
   gives p < 0.05; hurts if negative with the same p; otherwise this sample can't tell. Wrong answers at 80 and
   above (the doubling threshold) are counted per arm.

Answers come from the claude rung only (ANSWER_RUNGS, unless set): a fallback model would mix two players in one
comparison. A failed answer is counted as not right and reported; a run with failures should be redone.

Writes games/ablate-<time>/ (tags.json, results.jsonl, report.md). The report holds no question text or answer,
so it can be published.
"""
import argparse
import json
import math
import os
import re
import time
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor

from dotenv import load_dotenv

from evening import brain, practice

CHANGED = re.compile(r"(изменили|заменили|изменено|заменено)", re.I)
TAGS = brain.schema("tags", {"techniques": {"type": "array", "items": {"type": "integer"}}})


def techniques():
    return [l for l in brain.ASSOCIATIONS.splitlines() if l.startswith("- ")]


def tag(q, tech):
    """Numbers (1-based) of the techniques that would have led a player to this answer."""
    qid, _, _, slides, k, _ = q
    listing = "\n".join(f"{i}. {t[2:]}" for i, t in enumerate(tech, 1))
    text = ("Вот приёмы, которые помогают игроку «Что? Где? Когда?» найти ответ:\n" + listing +
            f"\n\nВопрос: {slides[0]['text']}\nАвторский ответ: {k['answer']}\nКомментарий автора: {k['comment']}\n\n"
            "Какой приём решает этот вопрос: без него игрок до ответа не дошёл бы? Назови один, самое большее два "
            "номера; если ни один не решает, верни пустой список.")
    url, model, key = brain.need_env("LISTEN_URL", "LISTEN_MODEL", "LISTEN_API_KEY")
    for attempt in range(3):
        try:
            got = {n for n in brain.openai_chat(url, key, model, text, [], TAGS, 60)["techniques"][:2] if 1 <= n <= len(tech)}
            break
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2)
    changed = next((i for i, t in enumerate(tech, 1) if "Какое слово мы изменили" in t), None)
    if changed and CHANGED.search(slides[0]["text"]):
        got.add(changed)
    return sorted(got)


def sign_p(up, down):
    n, k = up + down, min(up, down)
    if n == 0:
        return 1.0
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("sets", nargs="+")
    p.add_argument("--runs", type=int, default=4)
    p.add_argument("--workers", type=int, default=10)
    p.add_argument("--only", type=int, nargs="+", help="ablate only these techniques (1-based)")
    p.add_argument("--tags", help="reuse the tags.json of an earlier run")
    args = p.parse_args()
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    os.environ.setdefault("ANSWER_RUNGS", "claude")

    questions = [(f"{os.path.basename(s)[:-6]} {q[0]}",) + q[1:] for s in args.sets for q in practice.set_questions(s)]
    tech, full = techniques(), brain.ASSOCIATIONS
    out = os.path.join("games", f"ablate-{time.strftime('%Y%m%d-%H%M%S')}")
    os.makedirs(out)
    if args.tags:
        tags = json.load(open(args.tags))
    else:
        with ThreadPoolExecutor(args.workers) as pool:
            tags = dict(zip([q[0] for q in questions], pool.map(lambda q: tag(q, tech), questions)))
    json.dump(tags, open(os.path.join(out, "tags.json"), "w"), ensure_ascii=False, indent=1)
    which = args.only or range(1, len(tech) + 1)
    targeted = {i: [q for q in questions if i in tags[q[0]]] for i in which}
    print("tagged:", {i: len(v) for i, v in targeted.items()})

    model = brain.Waterfall()
    results = defaultdict(lambda: defaultdict(list))  # arm -> qid -> rows
    arms = [("full", full, {q[0]: q for v in targeted.values() for q in v}.values())]
    arms += [(f"-{i}", "\n".join(l for l in full.splitlines() if l != tech[i - 1]), targeted[i]) for i in which]
    with open(os.path.join(out, "results.jsonl"), "w") as f:
        for arm, text, qs in arms:
            brain.ASSOCIATIONS = text
            with ThreadPoolExecutor(args.workers) as pool:
                for r in pool.map(lambda q: practice.ask(model, q), [q for q in qs for _ in range(args.runs)]):
                    r["arm"] = arm
                    results[arm][r["q"]].append(r)
                    f.write(json.dumps(r, ensure_ascii=False) + "\n")
                    f.flush()
            print(arm, "done", flush=True)
    brain.ASSOCIATIONS = full

    def right(rows):
        return sum(r["right"] is True for r in rows)

    def sure_wrong(rows):
        return sum(r["right"] is False and (r.get("confidence") or 0) >= 80 for r in rows)

    lines = [f"# Ablation: {os.path.basename(out)}", "",
             f"Sets: {', '.join(os.path.basename(s) for s in args.sets)}. {args.runs} runs per question and arm. "
             "Full guidance against the guidance without one technique, on the questions tagged with it.", "",
             "| # | technique | questions | right, full | right, without | sum d | better / worse | sign p | "
             "wrong at 80+, full / without | verdict |", "|---|---|---|---|---|---|---|---|---|---|"]
    for i in which:
        qs = [q[0] for q in targeted[i]]
        d = [right(results["full"][q]) - right(results[f"-{i}"][q]) for q in qs]
        up, down = sum(x > 0 for x in d), sum(x < 0 for x in d)
        pv = sign_p(up, down)
        verdict = ("helps" if sum(d) > 0 else "hurts") if pv < 0.05 and sum(d) else "can't tell"
        n = len(qs) * args.runs
        lines.append(f"| {i} | {tech[i - 1][2:70]}… | {len(qs)} | {sum(right(results['full'][q]) for q in qs)}/{n} | "
                     f"{sum(right(results[f'-{i}'][q]) for q in qs)}/{n} | {sum(d):+d} | {up} / {down} | {pv:.2f} | "
                     f"{sum(sure_wrong(results['full'][q]) for q in qs)} / {sum(sure_wrong(results[f'-{i}'][q]) for q in qs)} | "
                     f"{verdict} |")
    failed = sum(1 for arm in results.values() for rows in arm.values() for r in rows if r.get("error"))
    lines += ["", f"Failed answers (right: None, counted as not right): {failed}."]
    open(os.path.join(out, "report.md"), "w").write("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
