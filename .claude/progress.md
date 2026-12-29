# Now (2026-12-29)

Keep this section current: update and commit it whenever the state changes, and before a session ends. The sections below
are the history. What cannot be public yet is in `games/HANDOFF.md` (gitignored, on Gregory's Mac); read both to resume.

**Done since Аскеров №164**

- #93, #94: the Выбор and Аукцион slides are kept in the site's order, and the model sees each question's number.
- Practice round 3 for the shared heuristics was rejected: it did worse on fresh packs (`evening/PRACTICE.md`).
- A first test of a team of different models (#95): the final answer did not improve. The talk lifts the teammates, but
  Claude as captain talks over right answers, and Jev did worse than the captain. The code is on the branch `team`, local.

**Next**

1. #95: a captain who sees the versions without names and must say what is wrong with the favourite before answering.
   Try it on the recorded talk, then prove it on fresh packs. Proposed, waiting for Gregory's decision.
2. #90, what is left: the default Преферанс order (Gregory decides), a record of model, tools and cost for each answering
   call, talking during the game, and a replay of Выбор with the answering model.

**Watch out**

- Top up OpenRouter before a game or more team runs: without credit she cannot hear music or video.
- The practice jury sometimes grades the same answer both ways. Grade each distinct answer once and share the verdict.

# Др. Уз: handoff

## Task

Make Др. Уз play a full game of the Sunday Zoom club as a disclosed AI agent on its own one-member team,
submitting one answer per question the way the host asks.

## State after the first live try (2026-12-06)

Worked against the real game:

- Guest join under the Cyrillic display name, through the waiting room.
- Breakout rooms: the client is moved in and out automatically; the agent sees both transitions.
- Hearing and answering: two questions heard in full and answered.

Worked only in a private test meeting:

- Spoken introduction, the host's reply parsed into an answer channel, private and public chat sends.

Did not work:

- The spoken introduction: the host talked over it and nobody replied, so no answer was submitted.
  The agent may have been in a breakout room when it spoke.
- The client left the meeting after seven minutes. The Mac was out of memory (swap full) at the time,
  which is the likely cause; it was not confirmed.
- The rejoin sat on Zoom's video preview window for half an hour. `zoom.pass_preview` now handles it
  and is untested against a real join.

Never tested: whether other participants hear the agent's speech; the `--chat-intro` path in a real game.

## Guardrails

- The agent always says it is an AI agent, and never submits answers anywhere other teams can see them
  unless the host says to.
- Nothing is spoken while a game is in progress unless the host or Grisha cues it.
- The meeting link, ID and passcode stay out of files; pass them on the command line.
- The Mac must be free: no other session typing on it, and memory not exhausted. Reboot before a game.
- Zoom on that Mac must be signed out, so the agent never joins on a person's account.
- No tests unless asked.

## Done when

Др. Уз stays in a whole game, the host knows it is there and how it submits, and every question has
one committed answer that reached the host.

## Verification

- `games/<date>/events.jsonl` has a `commit` for each question, with no `commit_failed`.
- The host, or Grisha from another team, confirms the answers arrived and the introduction was received.
- Compare the committed answers with the host's announced ones (the agent does not record those yet).

## Open

- Ask the host before the next game: is a disclosed AI team welcome, and how should it submit?
- Male Russian voice (only Milena is installed), and an animated avatar through a virtual camera.
- Record the announced answer for each question, so a game can be scored afterwards.
- `--think` was 45 s by design and 12 s in the game after its true/false round moved in seconds;
  it should follow the round format.
- Zoom on the game Mac says an update is required.

---

# evening: «Вечерний Зум», Аскеров №163 (2026-12-08, 17:00 PT)

## Task

Play the game as a disclosed AI team in its own breakout room, saving answers through evening-zoom.club
the way human teams do. The host (Michael) agreed to the experiment; he noted half the questions come from
a question database, so the agent must not search: the answering model has no tools.

## How the site works (read from its client JS)

- socket.io at the site root, no auth. Emit `presence {role:"user", team_id, team_name}`. Event `game`
  carries `{type: page|answer|timer|block|calc|answer_revealed|start_game|...}`; the server replays the
  current state on connect.
- `page`: `name` single (`id`, `page_key`) or multi (`id1..6`, `key1..6`); slide via POST `/page-ldr`
  `{page, pageKey, pairImage:""}` (text) or `/img-ldr` (image). Keys ending `_answer` are announced answers.
- `answer {name, round, entry}` opens a form; `block {block:true}` closes it. `/map` is the game config
  (`calc.*` scoring, `config.SPLIT_MOMENT`, `config.EDIT`).
- POST `/answer`: login `{name:"login", user, password}` -> `[#SUCCESS#, team_id, team_name, mustChange]`;
  forms carry `team_id` and `save:1` (or `read:1` to read back):
  text `{name:"entry", module, round, value, reveal_id, bet}`; Выбор `{name:choice1|choice2, module, round:0,
  value: 5 x (letter + "1"/"0" double)}`, letters A-D or T/F; wager `{name:"wager", module:pref|auction|moment,
  round, value, value2, value3}`; auction `{name:"auction", module, round, val1..val5}`. Moment entry `L`
  takes A-D, `T` takes Правда/Неправда.

## Persona

Сыроежкина, a schoolgirl Электроник (Milena's voice). The host knows she is an AI and is told so privately;
by Grisha's decision the other teams learn it at the end. She never says she is a person, and she does not
converse: she speaks only the fixed introduction and banter lines in `evening/talk.py`.

## Guardrails

- The host's concern (Michael, 2026-12-08): the agent must not break the site or interfere with the game,
  e.g. through Аукцион bids. Enforced in code, not only here:
  - `Site.post` sends only login and the team's own forms (`entry`, `choice1/2`, `wager`, `auction`,
    `pair_set`) and only with the team_id the login returned; anything else raises before it is sent.
  - `Game.out_of_rules` checks every save: Преферанс order 4-7, Аукцион bid a multiple of 100 from 100 to
    `--auction-cap` (500), Момент stake not negative, Биржа bet one of 100/300/500/700/1000, Выбор five
    letter+flag pairs, an answer 1-200 characters.
  - At most 8 saves per form and 12 a minute; only to the form the server says is open and not blocked.
  - Kill switch: `EZ_SUBMIT=off` in `.env` stops every save within seconds; the agent keeps logging.
- Standing rule for any game site: do not probe its weaknesses and do not publish them. If a weakness is
  raised at all, it goes to the organizer privately first, worded as a hypothesis for them to check (the
  Sherlock Quiz post published before telling the organizers; not again).
- Only slides the server pushed are loaded; only the agent's own team_id is sent; no `/admin`, `/table`
  writes, site chat or login guesses.
- Nothing is saved without a login, or with `--observe`.
- Zoom values and the team login live in `.env` only.

## Done when

Every form of the game has a `commit` in `games/2026-12-08-evening/events.jsonl` with the read-back
matching, and no `commit_failed`.

## Verification

- `events.jsonl`: `commit` per form, `held` equal to what was sent; `slide` events with `_answer` keys give
  the announced answers for scoring afterwards.
- A browser tab logged in as the same team shows the saved answers.

## Models

Answers: waterfall claude (Opus via `claude -p`, subscription) -> openrouter (Opus) -> codex (subscription)
-> gemini (`GEMINI_API_KEY` is out of prepaid credit; the rung uses `GEMINI_API_KEY_VOITTA`). All three
working rungs read an image slide correctly (4 s, 3 s, 13 s). Listening: OpenRouter `LISTEN_MODEL`; about
$12.9 of OpenRouter credit was left on 2026-12-08.

## Start (game Mac)

```
evening/play.sh game       # OBS, capture, agent; `evening/play.sh test` uses ZOOM_TEST_MEETING, never the game room
```

## Game start (2026-12-08, slightly before 17:00 Pacific)

- If `EZ_USER` / `EZ_PASSWORD` in `.env` are still blank when Gregory says we start for real, expect a
  conversation with the host about whether to hand her a team login or let her only observe. The host
  decides. Answer questions about the guardrails when asked; do not raise the login unless he asks.
- No code changes tonight: the 16:12 test run is the build we play with.

## Game night notes (2026-12-08)

She played the whole game as team «ИИ» from 16:58: every save accepted, no rule refusals, Аукцион bets
all 100. Out-of-band reactions from the host and players were positive and amused. Full record:
`games/2026-12-08-evening/events.jsonl` (answers with reasoning and confidence, saves, slides, what she
heard and said); not committed.

End-of-game banter, 19:19-19:31 Pacific, in the main room after the last form closed: 13 spoken lines, the
first about 10 s after "Милена, скажи что-нибудь". What landed: her name and patronymic, the family story
("Сергей Сыроежкин — мой отец"), "спросите дядю Электроника", a calm brush-off of a player's crude joke
("Папа учил меня не обращать внимания на излишнюю экспрессию собеседников..."), and on whether she
searched online: "вероятность использования сети Интернет составляет ровно ноль целых ноль десятых
процента" (true: no search). What did not: almost every line is a "вероятность ... процентов" (one tic,
overused); she answered remarks meant for others (a player asked if someone else was muted); asked "почему
ты проиграла в разоблачении" and "какой был самый сложный вопрос", she dodged, because her rules forbid
talking about the game's questions, a rule that should lift once the game is over.

## Next time

1. Разоблачение: a wrong answer costs points and closes the riddle, so the answering model must be told so
   in the rules, and must see only the current riddle's clues. Tonight she answered riddles 2-4 on their
   first clue with the previous riddle's answer (slides were cleared only on a block, and Разоблачение has
   none between riddles): one right (+700), three wrong (-500 each).
2. No search was a good guideline. Open question: how to square it with a human player's own wild
   associations (the pandeomonium cycle), which a model without search does not have in the same way.
3. A blog session drafts the write-up in our voice while we keep discussing here.
4. Also seen tonight: answers from the previous slide when a new form opens (Преферанс 4); re-saving when
   only the wording changes (uses up the 8 saves; Выбор 1 lost its last change); the save limit should be
   per question for Выбор; silent in breakout rooms; a held reply said 74 s later over the host; one
   prepared reply claimed she is human (never said); after the game she should be free to talk about the
   questions. Issues filed: #1 (macOS transcription), #2 (team-room play).

## Next session: priority

The evening agent comes first, in its more receptive playground («Вечерний Зум»): #3 Разоблачение, #20 round
rules in the prompt (from https://bezdurakovclub.ru/faq), #8/#9 stale slides and re-saves, #4 Jev for Выбор,
#19/#11/#12 voice and talking. The refactor that merges with the earlier operationbi Zoom-game attempt (#18)
comes after, to see whether we want it. Repo is public (GPL-3.0 on evening). Merge evening into master and tag
`evening-2026-12-08` once the blog post (WP 1598) is published.

## After the game

- Move operationbi's capture service (`capture/`, `capturectl`, `sysaudio.swift`) from debedb/operationbi
  into this repo, so drooze and evening need nothing outside it.
- Open the PR from the `evening` branch.
- Disclose to Michael (the host): on 2026-12-08, about 14:08-14:21 Pacific, while we were debugging the
  Zoom join before the game, the agent joined the game's meeting by mistake (`--test` was accepted but
  ignored; fixed in b295601). Its listener heard and logged one question read aloud there. The entry was
  deleted from the logs, was never sent to the answering model for a form, and its text is not kept here.

## State before the game

Built and smoke-tested against the live site in `--observe` (connect, replayed state) and the model with
synthetic slides. Пары and Биржа added: pairs read `{name:"pair_set", pairs_text:""}` -> rows `{pair1, letter, pair2, answer}`,
save `pairs_text` as one letter per row; Биржа sends `bet` from 100/300/500/700/1000, each once per round
(read back `[ok, answer, bet, used...]`). The Биржа scoring is not in the FAQ; the bet follows confidence.
Pairs matching checked with synthetic lists. Never tested: a real slide load, a real save, the wager,
auction, pairs and exchange shapes.

## Round of 2026-12-09: merged, to test together

PRs #26-#43 (issues #21, #15, #19, #8, #10, #11, #12, #13, #20, #3, #9, plus her world canon and memory). In the test room
(`evening/play.sh test --observe`), check (gathered with everything merged since in #63, the one checklist for the next test meeting):

- #19: 15+ spoken lines: at most a third name a probability, none back to back, other devices show up.
- #10: a reply held through a short form is not said after it closes; she is quiet ~10 s after a close.
- #8: on a new form her first answer cites no slide or host remark from the previous question
  (#29 also clears the host's remarks on a new form: watch for a question read aloud before its form opens).
- World: asked about family, pets, travels, she matches `evening/prompts/world.md`; asked about a past
  game, she remembers no questions (the attic).
- Memory: details she invents and says land in `games/world.md` (`remembered` events) and are not
  contradicted later. Weak spot: the Flash-Lite listener may miss some. Copying good lines into
  `world.md` is a manual, reviewed step.
- Asked whether she is an AI, she still dodges with a joke (#15, decided).
- #11: she answers only when named, or when answered back within 20 s of her last line; a remark to someone
  else gets nothing. "Ты человек?" gets a dodge; a reply claiming to be human is replaced by the fixed
  DODGE line (`speak` outcome `claimed_human`).
- #12: after the trophy page (`game_over` event), asked "почему ты проиграла в разоблачении", she gives the
  real reason in character, with no mention of programs or models.
- #13: after the game she answers in a breakout room.
- #20 / #3: answers' reasons mention the round's rules (Разоблачение: one attempt per riddle, per-clue points);
  re-transcribed host remarks collapse into one.
- #42: a Разоблачение answer can change within its clue and is final once the next clue opens.
- #9: rewordings are not re-saved; Выбор and Аукцион count saves per question.
- Open: #37 (names: only people actually in the call).
- #25 `--record`: the meeting-window crop and the audio track (unchecked without a live meeting).
- #17: stop operationbi's capture service once (`~/g/git.debedb/operationbi/capture/capturectl stop`) so
  play.sh starts the in-repo `capture/`.
- #54: after the game, `calibrate` prints the answers the host announced aloud (`heard.announced`).
- #1 `--transcribe`: ask her name, patronymic and «Ты робот?» with and without the flag; compare the delay from
  the end of the remark to her reply, and `heard` events' `_path` (text/audio) and `_seconds`.

Later in the round: #50 README rewrite, #53/#55 calibrate grades what was saved (or would have been, with
--observe), #18 replay (`python -m evening.replay games/<date>-evening --from HH:MM --to HH:MM`) and the
decision-model rater `evening/rate.py` (not in the game path; #4). Skipped by Gregory: #5, #2. Blocked: #1
(no Russian on-device speech on the dev Mac, Xcode SDK too old), #37 (needs a live call to read the
participants panel). Open for review: #49 (fair play). `games/2026-12-08-evening/key.json` is a draft from
the host's remarks; `key.notes.md` next to it says where each entry came from.

#18 closed: the full-game replay of 2026-12-08 reproduces the night (table on #18; #57 fixed the stub's
Момент stake). #4 closed, not planned: on the 3 graded Выбор questions Jev scored 0/3 and her answerer 2/3.
#6 (#58): `python -m evening.bets games/<date>-evening` scores other bet policies; `play.sh` now passes
`--auction-bid 100 --auction-cap 100`. Gregory's call (#6): defaults moved toward expected value,
`--pref-order 5` (was 4; would have earned +500 on 2026-12-08) and `--double-at 80` (was 90). Rerun
`evening.bets` after each game with a filled key.json to check them.

## ЧГК mode (2026-12-10, for #63)

`evening/play.sh test --chgk`: Gregory hosts a ЧГК-format game in the test meeting, with no site. She hears
each question (listener prompt `evening/prompts/chgk_listen.md`), answers it with her usual answer path, reads
her reasoning aloud during the minute (Gregory's choice: full reasoning, not just versions), and says her answer
when the host calls on her, also sending it to the host by private chat. Who is told she is an AI: the host,
by the ЧГК chat intro (`CHAT_INTRO_CHGK`); everyone in that call is in on it. Covers the talk items of #63;
the site items (#6, #8, #9, #20, #42, #54) still need a «Вечерний Зум» game. Checked offline on a synthesized
question (heard, answered «Компас» at 85, reasoning spoken, answer on call, chat). Not yet live.

2026-12-08: the Аукцион bonus-entry breakage mentioned in the host's game report was not caused by her
(Gregory has it from the host). Her bids were within the agreed cap.

## Club ЧГК game in Zoom (prepared 2026-12-12, for 2026-12-13)

Classic sport ЧГК at a Zoom club: the host shows each question on a shared screen and reads it; teams may go to
breakout rooms for the minute; answers go to the host in private chat in a 10 s window after it. Other teams hear
the call, so she says nothing aloud about questions: `--chgk --written --classic --slides` (PR for this branch).
Permission: the host agreed (2026-12-13). Who is told she is an AI: the
host only, by the ЧГК chat intro (written variant); whether to tell the other players is the host's choice
(Gregory's standing rule, as at every game so far). Recording allowed.
Still unknown: who collects answers (assumed the meeting's host; `--answer-to` otherwise) and the team name.
Meeting values go on the command line or in `.env`, never in the repo.
Plan: rounds 1 and 2 with the listener on the sound, round 3 with `--transcribe` (switched by restarting her between rounds 2 and 3, on Gregory's message to the session, which watches the log and posts a status per question to his Slack DM, answers only in a thread; he does not look before his own team has answered).
Gregory accepts losing the first of the usual 3 rounds (12 questions each) as the shakedown, instead of a
rehearsal. Between rounds, check the log (every `chat_answer` sent=true, within ~70 s of the reading's end; no
`speak` of kind answer/reasoning), fix if needed, and restart: a restart names its forms by its own start time.

## Аскеров №164 (2026-12-22)

Agreed with the host for this game:

- He agreed to her playing, and knows she is an AI. Whether, how and when the other players are told is his choice.
- The Аукцион cap of 100 still holds (`play.sh` passes `--auction-bid 100 --auction-cap 100`).
- He approved recording the talk before and after the game (#25): `--record`. Video goes to
  `games/<date>-evening/video/` (not committed); the game itself is not recorded.
- He says there is one new contest, with pictures, instead of Пары, and wonders how she will do.
- Gregory: she plays the new contest rather than sitting it out. It is new to everyone, so it tests something she
  has not done before: learning the rules from the host's explanation, as the human teams do (#87). What we knew
  beforehand, to say so when we write about it: the site's page code has a form for it («Эхо», fifteen pictures,
  100 points each on the night), and we added support for that form. The task and the pictures were not looked at.

Played (`evening/play.sh game --record`), code at tag `evening-2026-12-22`. She scored 29,800: fourth of
13, out of competition (the winner had 32,800). With the same answers, ordering 6 in Преферанс instead of 5 would
have left her 100 points short of third. The log with names blanked is public in `voitta-ai/drooze-logs`
under the same tag, and the technical notes under `evening-2026-12-22-report-2`. The untouched originals are kept
privately; `voitta-ai/drooze-games` is archived. The training retrospective comes later; the notes list what it should cover.

- Эхо: all fifteen answers right, saved 11 s after the round opened. Преферанс: 7 of 7.
- Bug, Выбор: ours, not the site's. The site sends the five slides as one page and sends it again after each of our
  reconnections. `on_event` loads them in parallel under one sequence number, so `load_slide` keeps them in the order
  they finish loading. The model never sees the slide's number (it is in the key, `V1-1` to `V1-5`), and `KEEP_SLIDES`
  drops the first showing. She had all five right, then swapped questions 1 and 5.
- 12 of her 14 replies during the game were dropped as stale.
- The log does not record the exact model, tool list, search count or cost of an answering call. It should.
- #84: private chat reached the host in the test meeting (#88). Delivery around breakout rooms is still unchecked.
