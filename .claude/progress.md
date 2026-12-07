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
