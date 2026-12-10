"""A practice session between games: past questions with known answers, answered again through her real answer
path (brain.fill, the round's rules, the same models), several times each, and graded.

    .venv/bin/python -m evening.practice games/2026-12-08-evening games/2026-12-06 [--runs 3]
        [--associations FILE] [--label NAME] [--sample N]
    .venv/bin/python -m evening.practice --review games/practice-<time> [--sample N] [--seed S]

Each game directory needs a key.json (evening.calibrate's format; a past Др. Уз game keys its questions
"HH:MM #n", the time and number its log gives them). Only keyed questions are asked:
- «Вечерний Зум» (an events.jsonl with forms): each form sees the slides pushed from when it first opened to its
  last save, without answer slides and without what the host said aloud;
- Др. Уз (an events.jsonl with question events): each question is one text slide, asked as an open or
  true/false question.
- a question set (a .jsonl file, see set_questions): a published ЧГК pack with its official answers, graded
  by a model of another family (judge). A pack published after the answering models were trained cannot be
  remembered, so it tests reasoning and associations, not memory.
--associations swaps in another associations file (to compare a draft with evening/prompts/associations.md).
Results go to games/practice-<time>[-label]/results.jsonl, with a summary printed, and trainer.md next to
them: a sample of her misses with her reasoning and the authors' comment, for the human trainer's notes
(README, "Fair play for a model player"). Reads local logs only.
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


def set_questions(path):
    """A question set: JSONL of {id, text, answer, accept, comment, handout} (a published ЧГК pack, its official
    answers and what else counts). Questions with a handout are left out: practice shows text only."""
    out = []
    for line in open(path):
        q = json.loads(line)
        if not q.get("handout"):
            out.append((q["id"], QUIZ, "open", [slide(q["text"])], {k: q.get(k, "") for k in ("answer", "accept", "comment")}, None))
    return out


GRADE = brain.schema("grade", {"accepted": {"type": "boolean"}})


def judge(answer, k):
    """A published answer with its acceptance notes is graded by a model of another family than hers (the listener's
    Gemini, LISTEN_*):
    a player's answer counts if it means the official answer or one the notes accept, as a ЧГК jury would rule."""
    if not str(answer).strip():
        return False
    text = ("Ты — жюри «Что? Где? Когда?». Засчитывается ли ответ команды?\n"
            f"Авторский ответ: {k['answer']}\nЗачёт: {k['accept'] or '(не указан)'}\nКомментарий автора: {k['comment']}\n"
            f"Ответ команды: {answer}\n"
            "Засчитывай, если ответ по смыслу совпадает с авторским или с вариантом из зачёта (форма слова, порядок и "
            "лишние уточнения не мешают); не засчитывай другой предмет, более общий или неполный ответ.")
    url, model, key = brain.need_env("LISTEN_URL", "LISTEN_MODEL", "LISTEN_API_KEY")  # the listener's Gemini
    for attempt in range(3):
        try:
            return bool(brain.openai_chat(url, key, model, text, [], GRADE, 60)["accepted"])
        except Exception:
            if attempt == 2:
                raise
            time.sleep(2)


def graded(answer, k, need):
    if isinstance(k, dict):
        return judge(answer, k)
    if need == "true_false":  # «правда» is inside «неправда»: compare whole words
        return norm(answer) == norm(k)
    return right(answer, k)


def ask(model, q):
    """One answer to one question, graded. A failure is recorded (right: None), not raised: one timeout must
    not cost the session."""
    qid, rules, need, slides, k, index = q
    row = {"q": qid, "question": "\n\n".join(x["text"] for x in slides if x["text"])[-3000:],
           "key": k["answer"] if isinstance(k, dict) else k, "comment": k.get("comment", "") if isinstance(k, dict) else ""}
    try:
        got = brain.fill(model, rules, need, slides)
        it = got["items"][index] if index is not None else got
        row.update(answer=it.get("answer", ""), confidence=it.get("confidence", 0), reason=got.get("reason", ""),
                   rung=got.get("_rung"))
        row["right"] = graded(row["answer"], k, need)
    except Exception as e:
        row.update(answer=row.get("answer", ""), confidence=row.get("confidence", 0), right=None, error=str(e)[:300])
    return row


def review(out, sample, seed, only=None):
    """The trainer's sheet: a sample of the questions she missed in most runs, with her answers and reasoning
    next to the authors' answer and comment, and room for the trainer's note. Written to <out>/trainer.md."""
    import random

    by = defaultdict(list)
    for line in open(os.path.join(out, "results.jsonl")):
        r = json.loads(line)
        by[r["q"]].append(r)
    missed = [rs for q, rs in by.items() if sum(r["right"] is True for r in rs) * 2 < len(rs)
              and (not only or q.split(" ")[0] in only)]
    pool = [q for q in by if not only or q.split(" ")[0] in only]
    picked = random.Random(seed).sample(missed, min(sample, len(missed)))
    lines = [f"# Practice review: {os.path.basename(out)}", "",
             f"{len(missed)} of {len(pool)} questions missed in most runs; {len(picked)} sampled. For each: what a coach "
             "would tell a player about finding this kind of answer. Technique, not the answer: the notes become "
             "evening/prompts/associations.md, which never holds a question or an answer.", ""]
    for n, rs in enumerate(picked, 1):
        r = rs[0]
        lines += [f"## {n}. {r['q']}", "", r["question"], "",
                  f"**Authors' answer:** {r['key']}", "", f"**Comment:** {r['comment']}", "", "**Her answers:**", ""]
        for x in rs:
            lines.append(f"- {x['answer'] or '(none)'} ({x['confidence']}%): {x.get('reason', '')}")
        lines += ["", "**Trainer's note:**", "", "", ""]
    path = os.path.join(out, "trainer.md")
    with open(path, "w") as f:
        f.write("\n".join(lines))
    print(f"trainer's sheet: {path}")


def main():
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("games", nargs="*")
    p.add_argument("--runs", type=int, default=3)
    p.add_argument("--associations", help="answer with this associations file instead of the committed one")
    p.add_argument("--label", default="")
    p.add_argument("--workers", type=int, default=4)
    p.add_argument("--list", action="store_true", help="list the questions and the slides each would see; ask nothing")
    p.add_argument("--sample", type=int, default=8, help="questions on the trainer's sheet (0: none)")
    p.add_argument("--seed", type=int, default=0, help="which sample")
    p.add_argument("--coach", nargs="+", metavar="SET",
                   help="sample the sheet only from these sets or games (by name, e.g. gq-7476): keep the held-out ones unseen")
    p.add_argument("--review", metavar="DIR", help="only write the trainer's sheet for an earlier session")
    args = p.parse_args()
    if args.review:
        return review(args.review.rstrip("/"), args.sample, args.seed, args.coach)
    load_dotenv(os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), ".env"))
    if args.associations:
        brain.ASSOCIATIONS = "\n".join(l for l in open(args.associations).read().splitlines() if not l.startswith("#")).strip()

    questions = []
    for game in args.games:
        game = game.rstrip("/")
        if game.endswith(".jsonl"):
            questions += [(f"{os.path.basename(game)[:-6]} {q[0]}",) + q[1:] for q in set_questions(game)]
            continue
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
    results = []
    with ThreadPoolExecutor(args.workers) as pool, open(os.path.join(out, "results.jsonl"), "w") as f:
        for r in pool.map(lambda q: ask(model, q), [q for q in questions for _ in range(args.runs)]):
            results.append(r)
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            f.flush()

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
    right_conf = [r["confidence"] for r in results if r["right"] is True]
    wrong_conf = [r["confidence"] for r in results if r["right"] is False]
    if right_conf and wrong_conf:
        print(f"mean confidence when right {sum(right_conf) / len(right_conf):.0f}, when wrong {sum(wrong_conf) / len(wrong_conf):.0f}")
    failed = sum(1 for r in results if r.get("error"))
    if failed:
        print(f"{failed} answers failed (right: None), see results.jsonl")
    print(f"results: {out}/results.jsonl")
    if args.sample:
        review(out, args.sample, args.seed, args.coach)


if __name__ == "__main__":
    main()
