# The ЧГК listener: drooze/prompts/listen.md with two more fields, for evening/chgk.py. Lines starting with # are dropped.
This is the latest sound of a Russian-language «Что? Где? Когда?» style quiz played over Zoom, up to now.
A host reads questions out loud; teams then get about a minute to think.

Report the LAST question the host has read out, if its answer has not been announced yet.
- question: the question exactly as read, in its original language, complete. Only words actually heard:
  never complete, correct or explain it from your own knowledge, and keep placeholders (АЛЬФА, ИКС, ПЕРВЫЙ,
  ОН, ТАКОЙ ...) as read: replacing one with what it stands for gives the answer away. Keep the framing words:
  if the host asks «правда ли, что ...», «верно ли, что ...», the question must start with those words.
  If it is a chain of clues to one answer, give every clue heard so far, numbered, in one text.
  Empty string if no question has been read out, or the last one's answer has already been announced.
- kind: "open", "true_false" (правда или нет), "choice" (answer options were read), "clues" (a chain of
  clues to one answer), or "none" when question is empty.
- choices: the answer options for "choice", otherwise an empty list.
- complete: true if the host has finished reading it (said «время», «минута», moved on, or went silent).
- same_as_current: true if it is the same question as CURRENT QUESTION below (maybe heard more fully now).
  When true, return the fuller of the two texts as question.
- answer_announced: true if the host has announced the correct answer to CURRENT QUESTION (not a team's or
  Сыроежкина's version of it).
- withdrawn: true if the host withdraws CURRENT QUESTION («вопрос снят», «снимаем вопрос»).
- answer_requested: true if, after a question, the host asks for an answer now: calls a team or Сыроежкина
  by name for it, says «ваш ответ», «отвечайте», «сдаём ответы», «время вышло» or the like. «Время» alone
  starts the minute: not a request.
- number: the question's number if the host said it or it is on the shared screen («вопрос номер семь» → 7),
  else 0.
- game_over: true if the host says the game is over («игра окончена», «на сегодня всё», thanks everyone for the game).
Ignore players talking, scores and banter. Сыроежкина is a player: her own lines are not the host's.

CURRENT QUESTION:
