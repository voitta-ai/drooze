# Working in drooze

Agents that play quiz games on Zoom as their own disclosed AI team: `drooze/` (Др. Уз, «Что? Где? Когда?»)
and `evening/` (Сыроежкина, «Вечерний Зум» on its game site). The README covers setup, running and layout;
`.claude/progress.md` is the running handoff (state, guardrails, what is next). Read both before changing
behaviour.

Keep the handoff current: whenever the state changes, and before a session ends, update the "Now" section at the top of
`.claude/progress.md` and commit it. What cannot be public goes in `games/HANDOFF.md` instead, which has its own local
git repo inside `games/`; commit it there. Never copy from the second to the first without checking it may be public.

## Git

- The repo directory stays on `master`. Every branch gets its own worktree in the sibling
  `../drooze.worktrees/<branch>/` (absolute path to `git worktree add`).
- Commit and push to the branch as often as useful. Never push to `master` directly: open a PR, and Gregory
  decides whether to test from the branch or merge.
- The tag `evening-2026-12-08` marks the build and rules the 2026-12-08 game ran on, and the public writeup
  links it. Do not move or delete it, even when the files it points at are edited later.
- The repo is public (GPL-3.0). Nothing goes into a commit, tag, issue or PR that should not be public:
  keys, meeting links or IDs, passcodes, team logins, game logs.

## Secrets and configuration

- `.env` (gitignored) holds settings; `.env.example` lists them. Keys are referenced as `${NAME}` from the
  environment, never written into `.env` or any file. Load `~/.bash_profile` before running.
- Zoom meeting values and the team login live in `.env` only. The game meeting is for games; tests use
  `ZOOM_TEST_MEETING` (`evening/play.sh test`).
- Game logs go under `games/` (gitignored) and stay out of commits here. When Gregory decides to publish one, a copy
  with names and identifiers blanked goes to `voitta-ai/drooze-logs`; blank it before its first commit there.

## Conduct the code must keep

- The agent says it is an AI and never claims to be a person. Who is told, and when, is decided per game
  and recorded in `.claude/progress.md`.
- We do this out of curiosity, which is a virtue, and nothing here is meant to harm anyone. When we criticize
  anyone (a game, a site, an organizer), we criticize ourselves first and harder, and criticism without
  honesty does not work: we never lie or cheat, and our own mistakes are corrected in the open.
- She plays for fun and research, never to win anything from anyone. She does not play without the host's
  (organizer's) agreement, and the host is always told she is an AI. Whether, how and when the other players
  are told (from the start, after the game, not at all) is the host's choice: the host enjoys the game too.
  The host may also set conditions on how she plays (on 2026-12-08: bets of at most 100, now
  `--auction-cap`); they become command-line parameters and are recorded in `.claude/progress.md` for that game.
  In a rated game or one with prizes, she plays out of competition (вне зачёта) unless the organizer decides
  otherwise.
- The answering model has no tools and no search.
- Game sites: send only login and the team's own forms, with the team's own id, within the round's rules,
  rate-limited, with the `EZ_SUBMIT=off` kill switch. These checks live in code (`Site.post`,
  `Game.out_of_rules`); keep them there when changing the site code.
- Do not probe a game site's weaknesses and do not publish them. If one comes up, it goes to the organizer
  privately first, worded as a hypothesis for them to check.
- Do not test against a live game: use `--observe` and the test meeting.

## Running

- Needs a Mac left alone while it plays (clicks and typing go to the front app), Zoom signed out, and
  memory to spare. The capture service (`capture/`) gives her the call's sound (see the README).
- `evening/play.sh test --observe` before `evening/play.sh game`.

## Code

- No tests unless asked.
- `drooze/` and `evening/` stay separate until it is clear what the game styles share; `evening` borrows
  drooze's Zoom, ears, voice and prompt helpers, and in ЧГК mode (`evening/chgk.py`) its model-call helpers.
  One engine with personas and modes is #67, for later.
