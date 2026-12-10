"""Rate answer options with a decision model: a probability for each, from the earlier answerer in
debedb/operationbi. Set by RATE_URL, RATE_MODEL and RATE_API_KEY (see .env.example).

Not used in a game yet: choosing Выбор's answers and doubles with it is #4.
"""

import json
import logging
import os
import urllib.error
import urllib.request

INSTRUCTIONS = "Which option is the correct answer to this quiz question?"
NONE_OF_THESE = "None of the other options: the correct answer is something else"


def rate(question, options, exhaustive, timeout=10):
    """[(option, probability)] for options as the answer to question, most likely first.

    options is a list, or a dict of label -> option (Выбор's A-D). Unless the options are exhaustive, as a
    multiple-choice question's are, "(none of these)" is added.
    """
    labelled = options if isinstance(options, dict) else {f"v{i}": o for i, o in enumerate(options, 1)}
    criteria, shown = dict(labelled), {k: (k if isinstance(options, dict) else v) for k, v in labelled.items()}
    if not exhaustive:
        criteria["none"], shown["none"] = NONE_OF_THESE, "(none of these)"
    body = {"model": os.environ["RATE_MODEL"], "state": question,
            "questions": {"answer": {"type": "choice", "instructions": INSTRUCTIONS, "criteria": criteria}}}
    req = urllib.request.Request(os.environ["RATE_URL"], data=json.dumps(body).encode(), headers={
        "Authorization": f"Bearer {os.environ['RATE_API_KEY']}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            got = json.load(r)
    except urllib.error.HTTPError as e:
        raise RuntimeError(f"rate: HTTP {e.code}: {e.read().decode(errors='replace')[:300]}") from None
    probabilities = got["answers"]["answer"]["probabilities"]
    out = sorted(((shown[k], probabilities[k]) for k in shown), key=lambda r: -r[1])
    logging.info("ratings: %s", " | ".join(f"{p:.0%} {o}" for o, p in out))
    return out
