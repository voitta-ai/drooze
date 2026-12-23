# drooze

Agents that play quiz games on Zoom as their own one-member team, openly as AI players.

- **evening** (`evening/`): Сыроежкина plays «Вечерний Зум», an Аскеров-style game (Выбор, Преферанс, Пары,
  Разоблачение, Аукцион, Момент истины) run through the game site evening-zoom.club. This is the agent in
  active use.
- **Др. Уз** (`drooze/`): the first agent, for a «Что? Где? Когда?» game where the host reads questions aloud.
  It hears each question and commits one answer per question.

Both drive the Zoom desktop client on a Mac through the Accessibility API, hear the call through a local
capture service, and answer with language models that have no tools and no search.

## Contents

- [Build](#build)
- [Run evening](#run-evening)
  - [Before the first run on a Mac](#before-the-first-run-on-a-mac)
  - [Each run](#each-run)
  - [The capture service](#the-capture-service)
  - [Options](#options)
- [How evening plays](#how-evening-plays)
  - [Answers](#answers)
  - [Guardrails](#guardrails)
  - [Fair play for a model player](#fair-play-for-a-model-player)
  - [Сыроежкина in the call](#сыроежкина-in-the-call)
- [After a game](#after-a-game)
- [Run Др. Уз](#run-др-уз)
- [Layout](#layout)

## Build

Needs:

- macOS with the Zoom desktop client (`brew install --cask zoom`), signed out, and `cliclick`
  (`brew install cliclick`).
- BlackHole 2ch (`brew install --cask blackhole-2ch`): her speech is played into it and Zoom uses it as the
  microphone.
- The Russian voice Milena: System Settings → Accessibility → Spoken Content → System voice → Manage
  Voices → Russian → Milena. `say -v '?' | grep Milena` should list it.
- The Xcode Command Line Tools, to build the capture service's `sysaudio` helper (`capture/capturectl` builds
  it on first start), and `ffmpeg` for `--record`.
- OBS (`brew install --cask obs`), for her camera (evening).
- Accessibility and Screen & System Audio Recording permissions for the terminal that starts the agent.

```
uv venv -p 3.12 .venv
uv pip install -p .venv/bin/python -r requirements.txt
cp -n .env.example .env
```

`.env` names the environment variables that hold the model keys (`${NAME}`); it never holds a key. It holds
the Zoom meetings, the team login and the kill switch, and is not committed.

## Run evening

```
evening/play.sh test --observe   # our own meeting (ZOOM_TEST_MEETING), saving nothing to the site
evening/play.sh game             # the game's meeting (ZOOM_MEETING)
```

`play.sh` loads `~/.bash_profile`, quits Zoom so it holds only the meeting she opens, starts OBS (her
camera) and the capture service (her ears, `capture/`) if they are not running, then the agent with
`--zoom --chat-intro --banter`; extra arguments go to the agent. Ctrl-C stops the agent only: leave the
meeting in Zoom too. The Mac must be left alone while she plays: clicks and typing go to the front app.

### Before the first run on a Mac

1. The terminal that runs `play.sh` needs Accessibility and Screen & System Audio Recording (System
   Settings → Privacy & Security), and BlackHole 2ch must be installed.
2. Zoom on this Mac is hers alone and signed out: host test meetings from another device. One Zoom app
   cannot be in two meetings, and a host on the same Mac pulls her into the host's meeting.
3. Sound. The agent sets Zoom's microphone to "BlackHole 2ch" and its speaker to "MacBook Pro Speakers"
   (`MIC` and `SPEAKER` in `drooze/zoom.py`; `ZOOM_SPEAKER` in `.env` names another speaker). Her ears take
   the call's sound from Zoom itself, not from the speaker, so when the room must stay silent (another
   device in the same call nearby would echo), a device nobody hears will do, such as a second virtual
   device (`brew install blackhole-16ch`, then `ZOOM_SPEAKER=BlackHole 16ch`).
   Her own speech needs nothing more: `say` plays straight into BlackHole. To send this Mac's other sound
   into the call as well (a clip, a sound effect), make a Multi-Output Device in Audio MIDI Setup with
   BlackHole 2ch (clock source) and the speakers (drift correction on), and make it the system output.
   Zoom's speaker must stay the speakers, never the Multi-Output Device or "Same as System": the call
   would be fed back into her microphone. BlackHole appears once installed; if it does not, restart the
   Mac (or `sudo killall coreaudiod`).
4. Her camera. Set `OBS_WS_PASSWORD` in `.env` (any password: the agent uses it to switch OBS to the
   talking clip while she speaks), quit OBS, then run `.venv/bin/python -m evening.make_avatar obs` once.
   It creates the OBS profile and scene collection `Syroezhkina` (the idle `evening/avatar/loop.mp4` and
   the talking `talk.mp4`, both committed) and turns on OBS's WebSocket server with that password. The
   other `make_avatar` steps remake the pictures and are not needed for a run.
5. Approve the OBS Virtual Camera: start OBS, click Start Virtual Camera, allow it in System Settings →
   General → Login Items & Extensions. `systemextensionsctl list` should show it `[activated enabled]`
   and `system_profiler SPCameraDataType` should list "OBS Virtual Camera". (The "Media Extension"
   switch on OBS's row there may stay off; the camera does not need it.)
6. Quit and reopen Zoom (it lists cameras only at launch), then Settings → Video & effects → Camera:
   choose "OBS Virtual Camera" and check that the preview shows her portrait. If it shows the FaceTime
   camera, do not run with `--camera`: she would show this Mac's camera under her name.
7. Set `ZOOM_*` and `ZOOM_TEST_*` in `.env` (see `.env.example`); the test meeting must not be the game's.

### Each run

Run `evening/play.sh test --observe` first and admit her from the waiting room: her tile shows the
portrait, her microphone is BlackHole (the log says `audio_devices_set`), she says "Привет, это Сыроежкина"
once the call is quiet, and when you speak to her ("Сыроежкина, как тебя зовут?") she answers. Then
`evening/play.sh game` for the game.

The team login is `EZ_USER` / `EZ_PASSWORD` in `.env`, read again every few seconds: add them when the
host hands them out. Until then, and always with `--observe`, answers are only logged.

### The capture service

Her ears and eyes: `capture/capture.py`, a local HTTP server on port 8765 that serves the system audio
(`/audio`, 16 kHz mono PCM, from the `sysaudio` helper) and the screen (`/frame.jpg`, `/stream`).
`play.sh` starts it when nothing answers on the port; it keeps running after the agent stops.

```
capture/capturectl start --host 127.0.0.1   # what play.sh runs; builds sysaudio on first start
capture/capturectl status                   # running (pid), and its URL
capture/capturectl stop
```

- It runs as a launchd job (not at login), restarted if it exits; output goes to `capture/capture.log`.
- launchd runs the framework's `Python.app`, so the permission to grant is Screen & System Audio Recording
  for "Python", not for the terminal; without it she neither sees nor hears the call.
- Open `http://127.0.0.1:8765/` to see what she sees. If `/audio` answers 404, `sysaudio` did not build:
  `xcode-select --install`, then stop and start the service.
- One capture service per Mac: if another checkout's copy holds port 8765, `play.sh` uses it as is.
  Stop that one first (its own `capturectl stop`) so this checkout's code is what she hears through.
- `--transcribe` builds `capture/transcribe.swift` on its first run; that needs Command Line Tools for
  Xcode 26 (see `evening/transcript.py`).

### Options

| Option | What it does |
|---|---|
| `--observe` | never save to the site; only log answers |
| `--chgk` | a ЧГК game read aloud in the call, no site (`evening/chgk.py`): with `--reason-aloud` she reads her reasoning out during the minute; she gives the answer aloud when the host asks for it and sends it to the host in private chat (implies `--banter`) |
| `--reason-aloud` | with `--chgk`: read her reasoning out during the minute; without it she thinks silently and only answers when asked. The choice is in the log's `started` event and her chat intro |
| `--slides` | with `--chgk`: the host shows questions on a shared screen; the screen goes to the answering model with each question. Without it she answers from what she heard only |
| `--written` | with `--chgk`, for games where other teams hear the call: she never says an answer or reasoning aloud. She sends each answer to the host in private chat about 45 s after the reading ends, or at once when the host asks for answers; from a breakout room, where the host cannot be reached, it is held and sent on return to the main room. Refuses `--reason-aloud` |
| `--classic` | with `--chgk`: sport ЧГК rules, told to the answering model (a word in the question cannot be the answer or part of it) |
| `--answer-to NAME` | with `--chgk`: the display name answers go to in private chat (default: the meeting's host). Answers read `«team». Вопрос N. Ответ: ...` with `--team-name`, N as the host numbered it when heard |
| `--test` | join `ZOOM_TEST_MEETING`, never the game's (`play.sh test` passes it) |
| `--chat-intro` | introduce her to the host by private Zoom chat |
| `--team-name NAME` | with `--chat-intro`, ask the host to name her team so (one game's request) |
| `--banter` | her hello on joining, then replies when spoken to (implies `--listen`, `--zoom`) |
| `--transcribe` | transcribe the call on this Mac (macOS 26, `capture/transcribe.swift`) and send the listener text instead of sound; needs Command Line Tools for Xcode 26 to build. Sound is still sent when there is no text yet. |
| `--record` | video of the Zoom window and call sound before the first form and after the game; ask the host first |
| `--camera` | turn her camera (OBS) on in Zoom |
| `--double-at`, `--pref-order`, `--auction-bid`, `--auction-cap`, `--reveal-at`, `--stake-from` | wager policy (see `--help`) |

## How evening plays

### Answers

The site pushes every team the slide on show, the open answer form, the timer and the block that closes the
form. The agent loads each pushed slide and fills in the open form with the answering model. When a new form
opens, slides and host remarks from earlier questions are dropped. It saves again only when the answer
changes in meaning, until the form closes.

- Answers come from a waterfall of models (`ANSWER_RUNGS`): Claude Opus through Claude Code on the
  subscription in `CLAUDE_OAUTH_TOKEN`, then OpenRouter, then the Codex CLI on its ChatGPT login, then
  Gemini. A rung that fails is skipped for two minutes. No rung gets tools or search.
- Each round's official rules (from https://bezdurakovclub.ru/faq) are in the prompt, with what they mean
  for the answer.
- Разоблачение: answered when the expected value says so; the answer can change while its clue is open and
  is final once the next clue opens. Wagers are placed once. Пары reads both lists from the site (so it
  needs the login). Биржа bets bigger the surer the answer, from the bets the round has not used.
- With `--listen`, what the host says aloud that bears on the question goes to the answering model too.

### Guardrails

The host asked that the agent not break the site or interfere with the game, so, in code:

- it sends only the login and its own team's forms, with its own team id;
- every save is checked against the round's rules (Аукцион bids at most `--auction-cap`; `play.sh` passes a bid and cap of 100, the limit agreed for 2026-12-08);
- at most 8 saves per question and 12 a minute;
- `EZ_SUBMIT=off` in `.env` stops every save within seconds, while the agent keeps logging.

No game site is probed for weaknesses. If one comes up, it goes to the organiser privately first.

### Fair play for a model player

A human player brings what they remember and the associations a life gives them; nobody at the table looks
anything up. She is held to the same line:

- **Her knowledge is her memory.** What the model learned before the game counts as a player's memory, gaps
  and false memories included. During a game nothing is looked up: no web search, no tools, no retrieval,
  for every model in the waterfall (enforced in `evening/brain.py`, not only asked for).
- **She sees what a team sees.** Only the slides the site pushes to every team and what is said aloud in the
  call. Answer slides are logged for scoring and never shown to the answering model.
- **Associations are hers, not borrowed.** A model's leaps come from patterns in what it read, a person's
  from what they lived; neither is a lookup, so both are fair. We do not add search or a hidden helper to
  make her leaps look more human; if her associations are flatter than a team's, that is part of the game.
- **She trains between games, as a team does.** After each game, a practice session on past questions
  (`evening/practice.py`) shows where her leaps fell short. It uses published packs she cannot have
  read, because they came out after her models were trained. Two things turn practice into
  technique:
  - the session itself, which compares her answers with the authors';
  - a human trainer (Gregory), who reads a sample of her misses with her reasoning and writes down what
    a coach would tell a player.

  What she learns goes into `evening/prompts/associations.md` as technique only: how such questions
  are built and where to look for the twist. It never holds a question, an answer or a fact taken from
  a past game. Those would be notes brought to the table, which is retrieval, not memory. The trainer
  coaches between games only; during a game nobody helps her.
- **She remembers how she played, never what was asked.** A player goes home knowing that they ordered too few in
  Преферанс, and orders more next time. So in games with bets we keep a log of her bets, their results and what other
  bets would have earned (`evening/STRATEGY.md`), and set the next game's bets from it. Questions, topics and
  answers stay out of it: that would be a question database. The answering model never sees the log.
- **How she plays is never hidden from the host.** The host knows she is an AI and how she plays; asked in
  the call whether she searched, she answers truthfully.

From 2026-12-08: on Преферанс 4 she wrote «сам эпизод с альбомом Джоплин я точно не помню, поэтому ответ
основан на подсказке про завод» and reasoned from the closing-factory clue to «пишущая машинка», the way a
player works from the one fact they have. Asked after the game whether she had used the internet, she said
the probability was «ровно ноль целых ноль десятых процента», which was true.

Open: answering with several models and a judge (#5) is closer to a team conferring than to one player
remembering. Whether that is still fair for a one-member team is undecided.

### Сыроежкина in the call

Сыроежкина (Милена Сергеевна) is a schoolgirl take on Электроник: calm, exact, polite, a little literal,
and erudite in moderation. Her world is fixed in `evening/prompts/world.md`. What she adds to it aloud is
kept in `games/world.md` on the game Mac and stays canon from then on.

- **Disclosure:** the host is told privately that she is an AI, and may announce her team. She herself
  dodges the question and never claims to be a person; a reply that does is replaced in code.
- **When she talks:** she says hello once on joining. After that she replies only when named, or answered
  back within 20 s of her last line, with no form open and the call quiet. A reply older than 15 s is
  dropped, and she keeps quiet for 10 s after a form closes.
- **After the game:** she may talk about the questions and her answers, honestly and in character. She
  may talk in a breakout room too.
- **Muted:** if Zoom keeps her muted (the host muted her), she says nothing and tries again later.

## After a game

Everything goes under `games/<date>-evening/` (not committed): `events.jsonl` (slides, forms, answers with
reasons and confidence, saves, what she heard and said), `evening.log`, the slides, and with `--record`
the videos.

```
.venv/bin/python -m evening.calibrate games/<date>-evening   # accuracy by confidence band, per round
.venv/bin/python -m evening.bets games/<date>-evening        # what other bet policies would have scored
.venv/bin/python -m evening.practice games/<date>-evening ...  # practice: past keyed questions asked again
```

It grades against a hand-filled `games/<date>-evening/key.json` (format in `evening/calibrate.py`).

## Run Др. Уз

```
source ~/.bash_profile
.venv/bin/python -m drooze --zoom-host <host of the link> --meeting <meeting id> --chat-intro
```

Without `--meeting` it attaches to the meeting the client is already in. `--chat-intro` introduces the
agent to the host by private chat and sends answers the same way; without it the agent speaks its
introduction and takes the answer channel from the host's spoken reply. `--no-intro` only listens.
Everything it hears and does is logged under `games/<date>/`.

## Layout

| File | Part |
|---|---|
| `evening/play.sh` | start everything and play |
| `evening/__main__.py` | the game: site events, forms, wagers, Zoom |
| `evening/site.py` | the site's socket.io feed, slides, login and answer forms |
| `evening/brain.py` | the answering waterfall, one form at a time |
| `evening/talk.py` | listening to the call, and her introduction and replies |
| `evening/record.py` | video before and after the game |
| `evening/calibrate.py` | confidence against accuracy, after a game |
| `evening/bets.py` | other bet policies scored on a game's answers, after a game |
| `evening/practice.py` | practice session between games: past keyed questions, answered again and graded |
| `evening/ablate.py` | which techniques in `associations.md` help: each left out, on the questions it targets |
| `evening/STRATEGY.md` | her bets and their results, game by game; never questions or answers |
| `evening/PRACTICE.md` | practice log: method, packs, results |
| `evening/prompts/associations.md` | technique learned in practice (never past questions or answers) |
| `evening/make_avatar.py` | her portrait, clips and the OBS scene |
| `evening/prompts/*.md` | the prompts: answer (with `rules.md` and `need.md`), hear (with `world.md`) |
| `drooze/__main__.py` | Др. Уз: the game loop and per-question state |
| `drooze/brain.py` | Др. Уз: hear a question, answer it, understand the host |
| `drooze/prompts/*.md` | Др. Уз's prompts: listen, answer, host |
| `drooze/zoom.py` | join, mute, audio devices, chat, breakout rooms (both agents) |
| `drooze/ax.py` | reading and pressing another app's controls |
| `drooze/ears.py` | sound and screen from the capture service |
| `drooze/voice.py` | speech into the call |
| `capture/` | the capture service: the screen and the system audio over local HTTP |
