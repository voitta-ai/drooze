# drooze

Др. Уз: an agent that joins a «Что? Где? Когда?» game on Zoom as its own one-member team.

It drives the Zoom desktop client on a Mac through the Accessibility API, says it is an AI agent, hears
each question, keeps one state per question, and commits one answer when the thinking time is up.

## Needs

- macOS with the Zoom desktop client, signed out, and `cliclick` (`brew install cliclick`).
- `BlackHole 2ch`: speech is played into it and Zoom uses it as the microphone.
- [operationbi](https://github.com/debedb/operationbi)'s capture service for the call's sound and the
  screen: `capture/capturectl start --host 127.0.0.1`.
- Accessibility and Screen & System Audio Recording permissions for the terminal that starts it.
- The Mac left alone while it plays: clicks and typed text go to whichever app is in front.

## Setup

```
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -r requirements.txt
cp -n .env.example .env
```

`.env` names the variables that hold the model keys; it never holds a key.

## Run

```
source ~/.bash_profile
.venv/bin/python -m drooze --zoom-host <host of the link> --meeting <meeting id> --chat-intro
```

Without `--meeting` it attaches to the meeting the client is already in. `--chat-intro` introduces the
agent to the host by private chat and sends answers the same way; without it the agent speaks its
introduction and takes the answer channel from the host's spoken reply. `--no-intro` only listens.
Everything it hears and does is logged under `games/<date>/` (gitignored).

## Layout

| File | Part |
|---|---|
| `drooze/__main__.py` | the game loop and per-question state |
| `drooze/brain.py` | model calls: hear a question, answer it, understand the host |
| `drooze/zoom.py` | join, mute, audio devices, chat, breakout rooms |
| `drooze/ax.py` | reading and pressing another app's controls |
| `drooze/ears.py` | sound and screen from the capture service |
| `drooze/voice.py` | speech into the call |
