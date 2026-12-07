"""The model calls: hear a question, answer it, understand the host's reply.

All three go through OpenAI-compatible chat completions endpoints, set by LISTEN_ and ANSWER_
variables as in operationbi's answerer (see .env.example).
"""

import base64
import io
import json
import os
import sys
import urllib.error
import urllib.request
import wave

from .ears import RATE

LISTEN_PROMPT = """This is the latest sound of a Russian-language «Что? Где? Когда?» style quiz played over Zoom, up to now.
A host reads questions out loud; teams then get about a minute to think.

Report the LAST question the host has read out, if its answer has not been announced yet.
- question: the question exactly as read, in its original language, complete. Keep the framing words:
  if the host asks «правда ли, что ...», «верно ли, что ...», the question must start with those words.
  If it is a chain of clues to one answer, give every clue heard so far, numbered, in one text.
  Empty string if no question has been read out, or the last one's answer has already been announced.
- kind: "open", "true_false" (правда или нет), "choice" (answer options were read), "clues" (a chain of
  clues to one answer), or "none" when question is empty.
- choices: the answer options for "choice", otherwise an empty list.
- complete: true if the host has finished reading it (said «время», «минута», moved on, or went silent).
- same_as_current: true if it is the same question as CURRENT QUESTION below (maybe heard more fully now).
  When true, return the fuller of the two texts as question.
- answer_announced: true if the host has announced the correct answer to CURRENT QUESTION.
Ignore players talking, scores and banter.

CURRENT QUESTION:
"""

ANSWER_PROMPT = """Ты — Доктор Уз, сильный игрок в «Что? Где? Когда?». Вопрос ниже ведущий прочитал вслух.
Скриншот показывает экран в этот момент: на нём может быть картинка или текст вопроса, а может быть
что-то постороннее — тогда не обращай на него внимания.

Ищи авторскую логику: игру слов, замены («ИКС», «АЛЬФА», «ОН»), подсказку в формулировке; из
правдоподобного и остроумного ответа автор обычно загадал остроумный.

Отвечай по-русски, даже если вопрос звучит иначе.
- answer: сам ответ, в той форме, в какой его сдают: слово, имя или короткая фраза, без пояснений.
  Тип «правда или нет»: ровно «правда» или «неправда». Тип «выбор»: один из вариантов, дословно.
- reason: одно предложение, почему.
- confidence: число от 0 до 100.

Тип вопроса: {kind}
Вопрос:
{question}
"""

HOST_PROMPT = """This is the sound of a Zoom quiz game right after a new participant, an AI agent called «Доктор Уз»,
said (in Russian) that it is an AI agent, here by invitation of Grisha, playing as its own one-member team,
and asked how and where to submit answers. Report what the host (or anyone answering for the host) replied.
- replied: true if someone answered the agent.
- allowed: "yes", "no" or "unclear" - whether the agent may play.
- channel: how answers are to be submitted: "chat_to_host" (private Zoom chat message to the host),
  "chat_to_everyone", "speak" (say it out loud when asked), "form" (a web form or another app), or "unclear".
- when: when answers are due, in the host's words, translated to English; empty if not said.
- summary: one or two sentences, in English, of what was said to the agent.
"""


def schema(name, properties):
    return {
        "type": "json_schema",
        "json_schema": {
            "name": name,
            "strict": True,
            "schema": {
                "type": "object",
                "properties": properties,
                "required": list(properties),
                "additionalProperties": False,
            },
        },
    }


STR, BOOL = {"type": "string"}, {"type": "boolean"}
QUESTION = schema("question", {
    "question": STR,
    "kind": {"type": "string", "enum": ["open", "true_false", "choice", "clues", "none"]},
    "choices": {"type": "array", "items": STR},
    "complete": BOOL,
    "same_as_current": BOOL,
    "answer_announced": BOOL,
})
ANSWER = schema("answer", {"answer": STR, "reason": STR, "confidence": {"type": "integer"}})
HOST = schema("host", {
    "replied": BOOL,
    "allowed": {"type": "string", "enum": ["yes", "no", "unclear"]},
    "channel": {"type": "string", "enum": ["chat_to_host", "chat_to_everyone", "speak", "form", "unclear"]},
    "when": STR,
    "summary": STR,
})


def llm(prefix):
    """(model, url, key) from PREFIX_MODEL, PREFIX_URL and PREFIX_API_KEY."""
    names = (f"{prefix}_MODEL", f"{prefix}_URL", f"{prefix}_API_KEY")
    missing = [name for name in names if not os.environ.get(name)]
    if missing:
        sys.exit(f"empty or not set: {', '.join(missing)} (see .env.example)")
    return tuple(os.environ[name] for name in names)


def chat(model, content, timeout, response_format):
    name, url, key = model
    body = json.dumps({
        "model": name,
        "messages": [{"role": "user", "content": content}],
        "response_format": response_format,
    }).encode()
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


def sound(pcm):
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return {"type": "input_audio", "input_audio": {"data": base64.b64encode(buf.getvalue()).decode(), "format": "wav"}}


def image(jpeg):
    return {"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + base64.b64encode(jpeg).decode()}}


def hear_question(model, pcm, current, timeout=30):
    text = LISTEN_PROMPT + (current or "(none yet)")
    return chat(model, [{"type": "text", "text": text}, sound(pcm)], timeout, QUESTION)


def answer(model, question, kind, frame, timeout=45):
    content = [{"type": "text", "text": ANSWER_PROMPT.format(kind=kind, question=question)}]
    if frame:
        content.append(image(frame))
    return chat(model, content, timeout, ANSWER)


def host_reply(model, pcm, timeout=30):
    return chat(model, [{"type": "text", "text": HOST_PROMPT}, sound(pcm)], timeout, HOST)
