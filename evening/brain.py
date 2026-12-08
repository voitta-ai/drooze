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
import subprocess
import tempfile
import threading
import time
import urllib.error
import urllib.request

RULES = {
    "choice1": "«Выбор», один из четырёх: пять вопросов, у каждого варианты A, B, C, D.",
    "choice2": "«Выбор», правда или неправда: пять утверждений, про каждое — правда это или нет.",
    "pref": "«Преферанс»: вопрос с открытым ответом, минута на размышление.",
    "numbers": "«Числа»: ответ — число; выигрывает самый близкий ответ.",
    "reveal": "«Разоблачение»: загадка из пяти подсказок; нужно понять, о ком или о чём речь. "
              "Подсказки идут по одной; показаны все, что уже открыты.",
    "auction": "«Аукцион»: тема и пять вопросов к ней номиналом 100–500; ответить можно на любые из них.",
    "moment": "«Момент истины»: один вопрос; тип ответа указан ниже.",
    "exchange": "«Биржа»: вопрос с открытым ответом; на каждый вопрос ставится одна из ставок 100, 300, 500, "
                "700, 1000, каждая один раз за раунд, так что confidence решает, какую ставку поставить.",
    "pair": "«Пары»: два списка; каждому элементу левого списка нужно подобрать пару из правого. "
            "Все 15 пар верно — большой бонус, иначе очки за каждую верную пару.",
}

PROMPT = """Ты — Милена Сыроежкина, ИИ-агент и отличница, сильный игрок интеллектуальных викторин (как «Что? Где? Когда?» и «Своя игра»).
Идёт игра по правилам клуба «Без дураков». Раунд: {rules}

Ниже слайды, которые ведущий показал с тех пор, как закрылся прошлый бланк, по порядку; у каждого —
заголовок и текст, у некоторых — картинка. Среди них могут быть посторонние (заставки, таблица).
Отвечай только из своих знаний и рассуждения.

Ищи авторскую логику: игру слов, подсказку в формулировке. Отвечай по-русски.
confidence — твоя честная вероятность, что ответ верный, от 0 до 100.

Что нужно: {need}

Слайды:
{slides}
"""

NEED = {
    "choice1": "ответы на все пять вопросов, по порядку номеров: буква A, B, C или D у каждого. "
               "Если вопроса нет на слайдах, всё равно дай лучшую догадку и низкую confidence.",
    "choice2": "оценки всех пяти утверждений, по порядку номеров: T (правда) или F (неправда). "
               "Если утверждения нет на слайдах, всё равно дай лучшую догадку и низкую confidence.",
    "open": "ответ на последний показанный вопрос: слово, имя, число или короткая фраза, без пояснений. "
            "Если вопроса на слайдах нет, answer — пустая строка и confidence 0.",
    "number": "ответ на последний показанный вопрос — одно число, цифрами, без единиц и пробелов. "
              "Если вопроса на слайдах нет, answer — пустая строка и confidence 0.",
    "letter": "ответ на последний показанный вопрос — буква варианта: A, B, C или D. "
              "Если вопроса на слайдах нет, answer — пустая строка и confidence 0.",
    "true_false": "ответ на последний показанный вопрос: ровно «Правда» или «Неправда». "
                  "Если вопроса на слайдах нет, answer — пустая строка и confidence 0.",
    "auction": "ответы на пять вопросов темы (номиналы 100, 200, 300, 400, 500, по порядку). "
               "На вопрос, которого ещё не было на слайдах, answer — пустая строка и confidence 0.",
    "pairs": "для каждой строки левого списка, по порядку, — буква её пары из правого списка. Каждая буква "
             "правого списка должна быть использована, лучше всего ровно по одному разу.",
    "stake": "вопроса ещё нет, известна только его тема. Оцени, с какой вероятностью ты ответишь верно на "
             "вопрос этой темы; answer — название темы, как ты его понял.",
}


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
PAIRS = schema("pairs", {"items": {"type": "array", "items": item(STR)}, "reason": STR})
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


def fill(model, rules, need, slides):
    """Fill one form. need is a NEED key; slides are Site.slide() results, oldest first."""
    listing, images = [], []
    for n, s in enumerate(slides, 1):
        head = " / ".join(x for x in (s["top_title"], s["title"]) if x) or "(без заголовка)"
        text = s["text"] or ("(только картинка)" if s["image"] else "(пусто)")
        if s["image"]:
            images.append(s["image"])
            text += f"\n(картинка этого слайда приложена, №{len(images)} по порядку картинок)"
        listing.append(f"[{n}] {head}\n{text}")
    text = PROMPT.format(rules=rules, need=NEED[need], slides="\n\n".join(listing) or "(слайдов нет)")
    got = model.ask(text, images, {**SCHEMAS, "pairs": PAIRS}.get(need, ONE))
    if "items" in got:  # exactly five, whatever the model returned
        blank = {"choice1": "A", "choice2": "T"}.get(need, "")
        got["items"] = (got["items"] + [{"answer": blank, "confidence": 0}] * 5)[:5]
    return got
