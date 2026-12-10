# drooze

Др. Уз: an agent that joins a «Что? Где? Когда?» game on Zoom as its own one-member team.

It drives the Zoom desktop client on a Mac through the Accessibility API, says it is an AI agent, hears
each question, keeps one state per question, and commits one answer when the thinking time is up.

## Needs

- macOS with the Zoom desktop client, signed out, and `cliclick` (`brew install cliclick`).
- `BlackHole 2ch`: speech is played into it and Zoom uses it as the microphone.
- The capture service in `capture/` for the call's sound and the screen, on this Mac only:
  `capture/capturectl start` (`evening/play.sh` starts it). Building its `sysaudio` helper needs the Xcode
  Command Line Tools.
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
| `drooze/prompts/*.md` | the model prompts: listen, answer, host |

## evening: «Вечерний Зум»

`evening/` plays an Аскеров-style game (Выбор, Преферанс, Аукцион, Разоблачение, Момент истины; rules at
bezdurakovclub.ru/faq) through the game site evening-zoom.club, where every team reads the slides and saves
its answers. It is kept apart from `drooze/` until it is clear what the game styles share; it only borrows
`drooze.zoom` to sit in the call.

```
evening/play.sh game             # the game's meeting (ZOOM_MEETING)
evening/play.sh test --observe   # our own meeting (ZOOM_TEST_MEETING), saving nothing to the site
```

`play.sh` loads `~/.bash_profile`, quits Zoom so it holds only the meeting she opens, starts OBS (her
camera) and the capture service (her ears) if they are not running, then the agent; extra arguments go to
the agent. Ctrl-C stops the agent only: leave the meeting in Zoom too.

### Before the first run on a Mac

1. The terminal that runs `play.sh` needs Accessibility and Screen & System Audio Recording (System
   Settings → Privacy & Security), and BlackHole 2ch must be installed.
2. Zoom on this Mac is hers alone and signed out: host test meetings from another device. One Zoom app
   cannot be in two meetings, and a host on the same Mac pulls her into the host's meeting.
3. Run `.venv/bin/python evening/make_avatar.py obs` once to create the OBS profile and scene `Syroezhkina` (the looping
   `evening/avatar/loop.mp4`).
4. Approve the OBS Virtual Camera: start OBS, click Start Virtual Camera, allow it in System Settings →
   General → Login Items & Extensions. `systemextensionsctl list` should show it `[activated enabled]`
   and `system_profiler SPCameraDataType` should list "OBS Virtual Camera". (The "Media Extension"
   switch on OBS's row there may stay off; the camera does not need it.)
5. Quit and reopen Zoom (it lists cameras only at launch), then Settings → Video & effects → Camera:
   choose "OBS Virtual Camera" and check that the preview shows her portrait. If it shows the FaceTime
   camera, do not run with `--camera`: she would show this Mac's camera under her name.
6. Set `ZOOM_*` and `ZOOM_TEST_*` in `.env` (see `.env.example`); the test meeting must not be the game's.

### Each run

Run `evening/play.sh test --observe` first and admit her from the waiting room: her tile shows the
portrait, her microphone is BlackHole (the log says `audio_devices_set`), she says "Привет, это Сыроежкина" once
the call is quiet, and when you speak to her ("Сыроежкина, как тебя зовут?") she answers. Then `evening/play.sh game` for the game.

The player is Сыроежкина (first name Милена, after her voice, said only when asked), a schoolgirl take on Электроник: calm, exact, polite, a little literal. Only the
host is told she is an AI (`--chat-intro`, privately), and the host may announce her team to the others (on
2026-12-08 the host named team «ИИ» aloud at the start); she herself still dodges the question, and no line she
says claims she is a person.

Answers come from a waterfall of models (`ANSWER_RUNGS`): Claude Opus through Claude Code on the
subscription in `CLAUDE_OAUTH_TOKEN`, then OpenRouter, then the Codex CLI on its ChatGPT login, then Gemini.
A rung that fails is skipped for two minutes. `--listen` sends the last minute of the call to the `LISTEN_`
model while someone talks, and passes what the host says aloud to the answers. `--banter` speaks her
hello once on joining (Milena's voice, into BlackHole), then replies only when someone in the call speaks
to her: the listener writes the reply as it hears the call, in character and by name if the person
introduced themselves, never about the current question or anything only the site shows. Her first reply
adds that her connection lags a little. If Zoom keeps her muted after she
unmutes (the host muted her), she says nothing and tries again at the next chance.

The site pushes the slide on show, the open answer form, the timer and the block that closes the form.
The agent loads each pushed slide, fills in the open form with the answering model (no tools, no search),
and saves it again whenever a new slide changes the answer, until the form closes. Разоблачение is saved
once per riddle, and wagers once. Пары reads both lists from the site (so it needs the login) and saves one
letter per row with every letter used; Биржа bets bigger the surer the answer, from the bets the round has
not used yet.

The host asked that the agent not break the site or interfere with the game, so: it sends only login and
its own team's forms, checks every save against the round's rules (Аукцион bids at most `--auction-cap`,
500), saves at most 8 times a form and 12 a minute, and stops saving within seconds when `.env` says
`EZ_SUBMIT=off`.

The team login is `EZ_USER` / `EZ_PASSWORD` in `.env`, read again every few seconds: add them when the
host hands them out. Until then, and always with `--observe`, answers are only logged. `--zoom` joins
`ZOOM_MEETING` from `.env` (`ZOOM_TEST_MEETING` with `--test`), stays muted and accepts breakout rooms. Wager policy flags: `--double-at`,
`--pref-order`, `--auction-bid`, `--reveal-at`, `--stake-from`. Logs and slides go under
`games/<date>-evening/`.

| File | Part |
|---|---|
| `evening/__main__.py` | the game: site events, forms, wagers, Zoom |
| `evening/site.py` | the site's socket.io feed, slides, login and answer forms |
| `evening/brain.py` | the answering waterfall, one form at a time |
| `evening/talk.py` | listening to the call, and her introduction and banter |
| `evening/prompts/*.md` | the model prompts: answer (with `rules.md` and `need.md` by section), hear (with `world.md`, her canon: family, pets, travels; what she adds to it aloud is kept in `games/world.md` on the game Mac and stays canon from then on) |
