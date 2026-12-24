# Practice log

Between games Сыроежкина practises the way a team does: she answers questions from published ЧГК packs, her misses
are reviewed, and what is learned goes into `evening/prompts/associations.md` as technique, never as a question or
an answer. The rules for this (no help during a game, technique only, a human trainer) are in the README, "Fair play
for a model player". Discussion: issue #14.

## Method

- **Questions.** Packs from [gotquestions.online](https://gotquestions.online) that were played and published after
  the answering model's training cutoff (June 2026), so she cannot have seen them. Questions with a handout are left
  out: practice shows text only. The questions themselves are not reproduced here; the pack links are below.
- **Answering.** Her real answer path (`brain.fill`, the same prompt as in a game), several runs per question.
- **Grading.** A model of another family (the listener's Gemini Flash-Lite) acts as the jury: the official answer,
  what else counts, and the authors' comment against her answer (`practice.judge`).
- **Coaching and held-out packs.** The human trainer (Gregory) sees a sample of her misses from the coaching packs
  only (`trainer.md`, `--coach`) and writes what a coach would tell a player. Techniques from his notes and from the
  automated review are tested on held-out packs nobody has looked at.
- **Rule.** A draft is kept only if it beats no guidance on the held-out packs by more than run-to-run spread.

| pack | played | usable questions | role |
|---|---|---|---|
| [7476](https://gotquestions.online/pack/7476) Строгий синхрон «Нулевой километр» | 2026-11-01 | 40 | coaching, round 1 |
| [7472](https://gotquestions.online/pack/7472) Отбор на СтудЧР, 3 этап | 2026-11-25 | 32 | coaching, round 2 |
| [7469](https://gotquestions.online/pack/7469) Звёздная лига, игра II | 2026-10-17 | 33 | coaching, round 2 |
| [7475](https://gotquestions.online/pack/7475) Кубок Бесконечности, 3-й этап | 2026-10-31 | 33 | held out |
| [7440](https://gotquestions.online/pack/7440) КРАФТ №12 | 2026-09-05 | 34 | held out |
| [7439](https://gotquestions.online/pack/7439) Открытый чемпионат Чехии — 2026 | 2026-10-03 | 102 | held out |
| [7477](https://gotquestions.online/pack/7477) 12 часов полёта | 2026-08-31 to 12-01 | 30 | held out, round 3 |
| [7482](https://gotquestions.online/pack/7482) КРАФТИК №6 | 2026-09-26 to 11-03 | 31 | held out, round 3 |
| [7483](https://gotquestions.online/pack/7483) «В пыли этой планеты» | 2026-09-06 to 10-09 | 33 | held out, round 3 |
| [7484](https://gotquestions.online/pack/7484) XXIV ОВСЧ, 2 этап | 2026-12-09 to 12-21 | 32 | held out, round 3 |
| [7485](https://gotquestions.online/pack/7485) Борисфен 16: Борщаговка | 2026-09-27 to 12-06 | 34 | held out, round 3 |

## Results

### Round 1 (2026-12-10)

Coaching on 7476 (75% right without guidance); 10 misses reviewed by the trainer; 8 techniques drafted.
Held-out 7475, 3 runs: 68/99 without guidance, 67/99 with it. No gain: the draft was not used.

### Round 2 (2026-12-10)

Coaching on 7472 and 7469 (68% each); 10 more misses reviewed; the draft grew to 12 techniques, the largest new one
being answer form for "which word did we change" questions (answer the original word alone).
Held-out 7475, 7440, 7439 (169 questions, 3 runs):

| | right | per run | wrong at 80+ confidence |
|---|---|---|---|
| no guidance | 385/507 (76%) | 129, 129, 127 | 10 |
| draft 2 | 402/507 (79%) | 134, 133, 135 | 5 |

Two checks afterwards:
- 64 of the no-guidance answers had come from a fallback model. On Claude's answers only, 75.2% → 79.7%; the
  fallback had scored higher, so the mix worked against the draft. Experiments now answer with Claude only.
- Re-graded on the original word alone, 4 of 26 unguided "which word did we change" misses become right: at most 4
  of the +11 gain on those questions is the judge's strictness.

Draft 2 is in `associations.md` (#65). Since it was chosen on 7475, 7440 and 7439, those packs no longer count as
held out for later decisions.

### Round 3 (2026-12-23)

Coaching on her misses in recent games, not on ЧГК packs. Three changes were drafted: a
longer "say it aloud" line (also write it down, and look for a known phrase a letter or two away), and two new
techniques (start from the one association everybody has with a named person; an early version may be only part of the
answer, to be joined with the next clue). Held-out 7477, 7482, 7483, 7484, 7485 (160 questions, 3 runs, Claude only,
both arms at the same time, no failed answers):

| | right | per run | wrong at 80+ confidence |
|---|---|---|---|
| current guidance | 433/480 (90%) | 146, 143, 144 | 16 |
| draft 3 | 420/480 (88%) | 142, 139, 139 | 20 |

The draft was better on 4 questions and worse on 14 (two-sided sign test, p = 0.03). **Rejected**; `associations.md` is
unchanged. The judge graded a few near-identical answers differently, in both directions. ЧГК questions hardly test
clues that come one at a time, which is where two of the changes came from, so this says nothing about Разоблачение.
These five packs no longer count as held out.

### Per-technique ablation

`evening/ablate.py`, on the round-2 held-out packs (169 questions), answers from Claude only, 4 runs per question
and arm, no failed answers. Each question was first tagged (by the judge's model, from its text, answer and comment,
before any answer was seen) with the one or two techniques that decide it. Then the full guidance and the guidance
without one technique answered the questions tagged with it. Rule fixed beforehand: "helps" or "hurts" needs a
two-sided sign test over the questions that changed at p < 0.05; otherwise this sample can't tell. Techniques 5 and
10 were tagged on 3 and 4 questions and were not tested.

| # | technique | questions | right, full | right, without | sum d | better / worse | sign p | wrong at 80+, full / without | verdict |
|---|---|---|---|---|---|---|---|---|---|
| 1 | Условия на форму ответа в вопросе — это фильтр, а не украшение. «Дву… | 20 | 71/80 | 66/80 | +5 | 3 / 0 | 0.25 | 2 / 0 | can't tell |
| 2 | «Какое слово мы изменили (заменили)?» — ответ: исходное слово, то, ч… | 43 | 137/172 | 118/172 | +19 | 12 / 2 | 0.01 | 2 / 10 | helps |
| 3 | Замена в вопросе обычно близка к исходному слову по смыслу или по фо… | 32 | 108/128 | 99/128 | +9 | 6 / 0 | 0.03 | 0 / 0 | helps |
| 4 | Грамматика замен не случайна. ИКС, ИГРЕК, ОН, ПЕРВЫЙ заменяют слово … | 53 | 169/212 | 161/212 | +8 | 6 / 2 | 0.29 | 2 / 4 | can't tell |
| 6 | Часто обыгрывается устойчивое сочетание, известная формула или профе… | 31 | 94/124 | 92/124 | +2 | 3 / 1 | 0.62 | 6 / 4 | can't tell |
| 7 | Если в вопросе есть общеизвестная опора (популярная книга, фильм, пе… | 29 | 95/116 | 91/116 | +4 | 5 / 1 | 0.22 | 0 / 0 | can't tell |
| 8 | Мета-ход: ответ может относиться не к предмету вопроса, а к самому п… | 12 | 36/48 | 32/48 | +4 | 4 / 1 | 0.38 | 1 / 0 | can't tell |
| 9 | Напиши версию или ключевое слово буквами и посмотри на него: буквы, … | 20 | 61/80 | 58/80 | +3 | 4 / 2 | 0.69 | 0 / 0 | can't tell |
| 11 | Вспомни, чем известен названный человек и что самое важное или самое… | 21 | 72/84 | 70/84 | +2 | 2 / 0 | 0.50 | 0 / 0 | can't tell |
| 12 | Описание поведения может быть метафорой явления природы или предмета… | 8 | 19/32 | 21/32 | -2 | 1 / 2 | 1.00 | 0 / 0 | can't tell |

- **Helps:** 2 (answer form for "which word did we change"), +19, and 3 (the replacement is close to the original
  word), +9. Without technique 2, confident wrong answers (80 and up) go from 2 to 10.
- **Can't tell:** the other eight. Seven lean positive, one (12) slightly negative, all within what 8 to 53
  questions at 4 runs can show.
- **Hurts:** none.

Decision: keep all twelve (two lines were reworded more generically before this run, and the full arm used that wording). Nothing is shown to hurt, and pruning chosen on packs that already chose the draft would
be biased; a pruned draft would need new packs to confirm.
