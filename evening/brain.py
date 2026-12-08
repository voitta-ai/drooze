"""The answering model: given the slides shown since the last form closed, fill in the form that is open.

It goes through an OpenAI-compatible chat completions endpoint set by ANSWER_ variables (see
.env.example). The model gets no tools: the host asked that the agent play without searching.
"""

import base64
import json
import os
import sys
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

PROMPT = """Ты — Доктор Уз, сильный игрок интеллектуальных викторин (как «Что? Где? Когда?» и «Своя игра»).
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


def llm(prefix="ANSWER"):
    names = (f"{prefix}_MODEL", f"{prefix}_URL", f"{prefix}_API_KEY")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        sys.exit(f"empty or not set: {', '.join(missing)} (see .env.example)")
    return tuple(os.environ[name] for name in names)


def chat(model, content, response_format, timeout=60):
    name, url, key = model
    body = json.dumps({"model": name, "messages": [{"role": "user", "content": content}], "response_format": response_format}).encode()
    req = urllib.request.Request(url, data=body, headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            reply = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"{name}: HTTP {e.code}: {e.read().decode(errors='replace')[:300]}") from None
    if "error" in reply:
        raise RuntimeError(f"{name}: {reply['error']}")
    text = reply["choices"][0]["message"]["content"]
    if not text:
        raise RuntimeError(f"{name}: empty reply")
    return json.loads(text)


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
        listing.append(f"[{n}] {head}\n{text}")
        if s["image"]:
            mime, data = s["image"]
            images.append({"type": "text", "text": f"Картинка слайда [{n}]:"})
            images.append({"type": "image_url", "image_url": {"url": f"data:{mime};base64," + base64.b64encode(data).decode()}})
    text = PROMPT.format(rules=rules, need=NEED[need], slides="\n\n".join(listing) or "(слайдов нет)")
    got = chat(model, [{"type": "text", "text": text}, *images], {**SCHEMAS, "pairs": PAIRS}.get(need, ONE))
    if "items" in got:  # exactly five, whatever the model returned
        blank = {"choice1": "A", "choice2": "T"}.get(need, "")
        got["items"] = (got["items"] + [{"answer": blank, "confidence": 0}] * 5)[:5]
    return got
