"""The answering model: given the slides shown since the last form closed, fill in the form that is open.

Models are tried as a waterfall (ANSWER_RUNGS, default claude,openrouter,codex,gemini); a rung that fails
is skipped for a while and the next one answers:
- claude: Claude Code (`claude -p`) on the subscription in CLAUDE_OAUTH_TOKEN, model ANSWER_CLAUDE_MODEL;
- openrouter: the OpenAI-compatible endpoint in ANSWER_URL / ANSWER_MODEL / ANSWER_API_KEY;
- codex: the Codex CLI on the ChatGPT subscription it is logged in with;
- gemini: Google's OpenAI-compatible endpoint with ANSWER_GEMINI_API_KEY, model ANSWER_GEMINI_MODEL.
No rung gets tools: the host asked that the agent play without searching.
"""

import base64
import json
import logging
import os
import re
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

from drooze import prompt

RULES = prompt.sections(__file__, "rules")  # by form name

PROMPT = prompt.load(__file__, "answer")

# how such questions are built and where to look for the twist, from practice between games: technique only,
# never a past question or answer (README, fair play); lines starting with # are notes for people
ASSOCIATIONS = "\n".join(l for l in prompt.load(__file__, "associations").splitlines() if not l.startswith("#")).strip()

NEED = prompt.sections(__file__, "need")  # by kind of answer


def schema(name, properties):
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name,
            "strict": True,
            "schema": {"type": "object", "properties": properties, "required": list(properties), "additionalProperties": False},
        },
    }


STR, INT = {"type": "string"}, {"type": "integer"}


def item(answer):
    return {"type": "object", "properties": {"answer": answer, "confidence": INT},
            "required": ["answer", "confidence"], "additionalProperties": False}


def five(answer):
    return schema("five", {"items": {"type": "array", "items": item(answer)}, "reason": STR})


SCHEMAS = {
    "choice1": five({"type": "string", "enum": ["A", "B", "C", "D"]}),
    "choice2": five({"type": "string", "enum": ["T", "F"]}),
    "auction": five(STR),
}
LIST = schema("list", {"items": {"type": "array", "items": item(STR)}, "reason": STR})
ONE = schema("one", {"answer": STR, "reason": STR, "confidence": INT})


PARK = 120  # seconds a failed rung is skipped


class Waterfall:
    def __init__(self):
        self.rungs = [r.strip() for r in os.environ.get("ANSWER_RUNGS", "claude,openrouter,codex,gemini").split(",") if r.strip()]
        self.parked = {}
        self.lock = threading.Lock()

    def ask(self, text, images, response_format):
        """images: [(mime, bytes)]. Returns the parsed JSON and records which rung answered in got["_rung"]."""
        errors = []
        for rung in self.rungs:
            with self.lock:
                if self.parked.get(rung, 0) > time.time():
                    continue
            started = time.time()
            try:
                got = RUNGS[rung](text, images, response_format)
                got["_rung"], got["_seconds"] = rung, round(time.time() - started, 1)
                return got
            except Exception as e:
                logging.warning("rung %s failed after %.0fs: %s", rung, time.time() - started, str(e)[:300])
                errors.append(f"{rung}: {str(e)[:200]}")
                with self.lock:
                    self.parked[rung] = time.time() + PARK
        raise RuntimeError("every rung failed: " + " | ".join(errors) if errors else "every rung is parked")


def openai_chat(url, key, model, text, images, response_format, timeout):
    content = [{"type": "text", "text": text}] + [
        {"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(data).decode()}} for mime, data in images]
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": content}], "response_format": response_format}).encode()
    req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{model}: HTTP {e.code}: {e.read().decode(errors='replace')[:300]}") from None
    if isinstance(reply, list):
        reply = reply[0]
    if "error" in reply:
        raise RuntimeError(f"{model}: {reply['error']}")
    out = reply["choices"][0]["message"]["content"]
    if not out:
        raise RuntimeError(f"{model}: empty reply")
    return json.loads(out)


def need_env(*names):
    missing = [n for n in names if not os.environ.get(n)]
    if missing:
        raise RuntimeError("not set: " + ", ".join(missing))
    return [os.environ[n] for n in names]


def rung_openrouter(text, images, fmt):
    url, model, key = need_env("ANSWER_URL", "ANSWER_MODEL", "ANSWER_API_KEY")
    return openai_chat(url, key, model, text, images, fmt, 45)


def rung_gemini(text, images, fmt):
    (key,) = need_env("ANSWER_GEMINI_API_KEY")
    model = os.environ.get("ANSWER_GEMINI_MODEL", "gemini-flash-latest")
    url = "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions"
    return openai_chat(url, key, model, text, images, fmt, 30)


def rung_claude(text, images, fmt):
    (token,) = need_env("CLAUDE_OAUTH_TOKEN")
    env = {k: v for k, v in os.environ.items() if k not in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN")}
    env["CLAUDE_CODE_OAUTH_TOKEN"] = token
    content = [{"type": "text", "text": text}] + [
        {"type": "image", "source": {"type": "base64", "media_type": mime, "data": base64.b64encode(data).decode()}} for mime, data in images]
    message = json.dumps({"type": "user", "message": {"role": "user", "content": content}})
    cmd = ["claude", "-p", "--model", os.environ.get("ANSWER_CLAUDE_MODEL", "opus"), "--tools", "", "--strict-mcp-config",
           "--setting-sources", "", "--no-session-persistence", "--input-format", "stream-json",
           "--output-format", "stream-json", "--verbose", "--json-schema", json.dumps(fmt["json_schema"]["schema"])]
    done = subprocess.run(cmd, input=message + "\n", capture_output=True, text=True, timeout=60, env=env,
                          cwd=tempfile.gettempdir())
    for line in reversed(done.stdout.splitlines()):
        try:
            event = json.loads(line)
        except ValueError:
            continue
        if event.get("type") == "result":
            if event.get("is_error") or not event.get("structured_output"):
                raise RuntimeError(f"claude: {str(event.get('result'))[:300]}")
            return event["structured_output"]
    raise RuntimeError(f"claude: no result (exit {done.returncode}): {done.stderr[-300:]}")


def rung_codex(text, images, fmt):
    with tempfile.TemporaryDirectory() as d:
        schema_file, out_file = os.path.join(d, "schema.json"), os.path.join(d, "out.json")
        with open(schema_file, "w") as f:
            json.dump(fmt["json_schema"]["schema"], f)
        cmd = ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "-s", "read-only", "-c", "web_search=disabled",
               "--output-schema", schema_file, "-o", out_file]
        for n, (mime, data) in enumerate(images):
            path = os.path.join(d, f"slide{n}.{mime.split('/')[-1]}")
            with open(path, "wb") as f:
                f.write(data)
            cmd += ["-i", path]
        cmd.append("-")  # the prompt comes on stdin
        done = subprocess.run(cmd, input=text + "\n\nНе запускай команды, отвечай сразу.", capture_output=True, text=True,
                              timeout=90, cwd=d)
        if not os.path.exists(out_file) or not open(out_file).read().strip():
            raise RuntimeError(f"codex: no answer (exit {done.returncode}): {done.stderr[-300:]}")
        return json.loads(open(out_file).read())


RUNGS = {"claude": rung_claude, "openrouter": rung_openrouter, "codex": rung_codex, "gemini": rung_gemini}


def pairs(model, rows, slides):
    """Match the pairs: rows are the site's {pair1, letter, pair2}; returns one letter per row, every letter used."""
    left = "\n".join(f"{n}. {r.get('pair1') or ''}" for n, r in enumerate(rows, 1))
    right = "\n".join(f"{r['letter']}. " + str(r.get("pair2") or "").split(". ", 1)[-1] for r in rows if r.get("letter"))
    extra = {"top_title": "", "title": "Бланк", "text": f"Левый список:\n{left}\n\nПравый список:\n{right}", "image": None}
    got = fill(model, RULES["pair"], "pairs", [*slides, extra])
    letters = [r["letter"] for r in rows if r.get("letter")]
    picks = [(i["answer"].strip().rstrip(".").upper(), i["confidence"]) for i in got["items"]][:len(rows)]
    picks += [("", 0)] * (len(rows) - len(picks))
    picks = [(a if a in letters else "", c) for a, c in picks]
    # a letter picked twice stays with its surest row; the other rows take the letters nobody picked
    owner = {}
    for n, (a, c) in sorted(enumerate(picks), key=lambda x: -x[1][1]):
        if a and a not in owner:
            owner[a] = n
    free = [x for x in letters if x not in owner]
    out = [a if a and owner.get(a) == n else "" for n, (a, _) in enumerate(picks)]
    for n in range(len(out)):
        if not out[n]:
            out[n] = free.pop(0) if free else picks[n][0] or letters[0]
    return out, got


FIVE_KEY = re.compile(r"[VA]\d-([1-5])$")  # Выбор and Аукцион: the slide's key holds its question's number


def fill(model, rules, need, slides, saved=None):
    """Fill one form. need is a NEED key; slides are Site.slide() results, oldest first; saved is what is already
    saved in this form, so an answer that means the same comes back word for word and is not saved again."""
    listing, images = [], []
    for n, s in enumerate(slides, 1):
        head = " / ".join(x for x in (s["top_title"], s["title"]) if x) or "(без заголовка)"
        number = FIVE_KEY.match(s.get("page_key") or "")
        if number:
            head = f"вопрос {number[1]} бланка / {head}"
        text = s["text"] or ("(только картинка)" if s["image"] else "(пусто)")
        if s["image"]:
            images.append(s["image"])
            text += f"\n(картинка этого слайда приложена, №{len(images)} по порядку картинок)"
        listing.append(f"[{n}] {head}\n{text}")
    text = PROMPT.format(rules=rules, need=NEED[need], associations=ASSOCIATIONS,
                         slides="\n\n".join(listing) or "(слайдов нет)")
    if saved:
        text += (f"\nУже сдано: {saved}\nГде твой ответ по смыслу тот же, повтори сданный дословно, не переформулируй; "
                 "меняй только то, что действительно изменилось.\n")
    got = model.ask(text, images, {**SCHEMAS, "pairs": LIST, "echo": LIST}.get(need, ONE))
    if "items" in got and need != "pairs":  # exactly as many as the form has, whatever the model returned
        size = 15 if need == "echo" else 5
        blank = {"choice1": "A", "choice2": "T"}.get(need, "")
        got["items"] = (got["items"] + [{"answer": blank, "confidence": 0}] * size)[:size]
    return got
