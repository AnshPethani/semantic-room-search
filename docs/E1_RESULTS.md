# E1: grounding results

Written 2026-12-01 from the two result folders under `results/e1/` (decisions D-124 to D-127,
D-196). Every number below was copied from their `summary.md` and `failures.md`; nothing was
recomputed or run. The combined table is `results/analysis/e1_table.csv`. Not read for this
document: `calls.jsonl` and `per_command.csv` (so the exact reason of each invalid-output row, a
JSON parse error or a validator rule, is not given here: it is in `calls.jsonl`).

## 1. Setup

- **n = 39 commands** (`data/e1_commands.json`): 12 explicit, 9 category, 9 need, 9 relational.
  Labels: `data/e1_labels_final.csv` (rooms where the object is plausible; the entry hall E is
  not labeled plausible for any of the 39 commands).
- **Methods and runs.** Run `20261117T232226Z`: `gemini_full` and `gemini_names_only` (model
  `gemini-3.5-flash-lite`). Run `20261117T233944Z`: `keyword`, `uniform`, `ollama_full` and
  `ollama_names_only` (model `llama3.1:8b`). `full` = the model sees the scene graph (rooms,
  areas, doors, the definition of "next to"); `names_only` = only the room IDs and names (D-124).
- **Scoring (D-125).** Rooms are ranked by `room_prior`. top-1 hit: the top room is labeled
  plausible; top-2 hit: one of the top two is. Tied rooms at the cut-off get the expected value
  under random tie-breaking, so a top-1 "score" below 1 can be a tie. Constraint match: exact set
  match of `room_constraint` with the expected one, over the 9 commands that have one;
  constraint null: `room_constraint` is null over the 30 commands without one (LLM methods
  only). A command with no LLM answer is a miss in every rate. LLM runs used no cache and calls
  to one provider started at least 6 s apart; latency is the backend latency of the successful
  attempt.

## 2. Results

### Combined table (overall, n = 39)

| Method | Model | top-1 | top-2 | constraint match | constraint null | latency mean (s) | median | p95 | fallback rows | invalid output |
|---|---|---|---|---|---|---|---|---|---|---|
| gemini_full | gemini-3.5-flash-lite | 88.5% | 97.4% | 100.0% | 100.0% | 1.05 | 1.06 | 1.33 | 0 | 0 (0.0%) |
| gemini_names_only | gemini-3.5-flash-lite | 80.8% | 93.6% | 66.7% | 100.0% | 1.08 | 1.08 | 1.39 | 0 | 0 (0.0%) |
| keyword | none | 76.9% | 84.4% | – | – | – | – | – | 0 | 0 (0.0%) |
| uniform | none | 37.2% | 62.6% | – | – | – | – | – | 0 | 0 (0.0%) |
| ollama_full | llama3.1:8b | 26.9% | 62.0% | 33.3% | 100.0% | 4.29 | 4.12 | 4.86 | 2 | 2 (5.1%) |
| ollama_names_only | llama3.1:8b | 6.0% | 37.6% | 11.1% | 96.7% | 5.01 | 4.86 | 6.27 | 3 | 3 (7.7%) |

Keyword and uniform call no model, so they have no latency or constraint rates ("–").

### By command type (top-1 / top-2)

| Method | explicit (12) | category (9) | need (9) | relational (9) |
|---|---|---|---|---|
| gemini_full | 91.7 / 100.0 | 88.9 / 88.9 | 83.3 / 100.0 | 88.9 / 100.0 |
| gemini_names_only | 91.7 / 100.0 | 88.9 / 100.0 | 83.3 / 100.0 | 55.6 / 72.2 |
| keyword | 100.0 / 100.0 | 90.7 / 92.6 | 68.5 / 84.4 | 40.7 / 55.6 |
| uniform | 45.8 / 72.8 | 38.9 / 65.9 | 40.7 / 68.9 | 20.4 / 39.3 |
| ollama_full | 27.8 / 91.7 | 50.0 / 79.6 | 7.4 / 33.3 | 22.2 / 33.3 |
| ollama_names_only | 4.2 / 62.5 | 5.6 / 27.8 | 3.7 / 29.6 | 11.1 / 22.2 |

Constraint match on the 9 relational commands: gemini_full 100.0%, gemini_names_only 66.7%,
ollama_full 33.3%, ollama_names_only 11.1%. Invalid-output rows are all in Ollama runs: category
(`ollama_names_only` 1 of 9) and relational (2 of 9 in both Ollama variants).

### Scene-graph ablation (full minus names only)

| Provider | top-1 | top-2 | constraint match | constraint null |
|---|---|---|---|---|
| gemini | +7.7 pp (88.5 vs 80.8) | +3.8 pp (97.4 vs 93.6) | +33.3 pp (100.0 vs 66.7) | +0.0 pp |
| ollama | +20.9 pp (26.9 vs 6.0) | +24.4 pp (62.0 vs 37.6) | +22.2 pp (33.3 vs 11.1) | +3.3 pp (100.0 vs 96.7) |

### Latency, hosted against local (answered calls of both variants pooled)

| Kind | Model | calls | mean (s) | median | p95 |
|---|---|---|---|---|---|
| hosted (gemini) | gemini-3.5-flash-lite | 78 | 1.07 | 1.06 | 1.34 |
| local (ollama) | llama3.1:8b | 73 | 4.64 | 4.44 | 6.15 |

Hosted latency includes the network; local latency depends on the machine it ran on (not
recorded in the result files).

## 3. Failure analysis

A *failure* is a command whose top-1 score is below 1 (`failures.md`); a fractional score is a
tie at the cut-off. Counts of top-1 misses: gemini_full 6 of 39, gemini_names_only 9, keyword 12,
ollama_full 32, ollama_names_only 38, uniform 39 (all, by construction: six rooms tie). Of these,
a score of 0 (the top room is not labeled): gemini_full 3, gemini_names_only 6, keyword 5,
ollama_full 24, ollama_names_only 32; the rest are ties (partial scores) or commands without an
answer.

**Causes are assigned by rule, by me, from the fields of `failures.md`; each failed example has
exactly one cause (the first that applies, in this order):**

1. *No LLM answer* (invalid output, counted as a miss).
2. *Relational command*: the failed command is of type relational (wrong neighbour room, a
   tie between the door neighbours, or the constraint ignored).
3. *Entry hall first*: the top-ranked room is E (never labeled plausible), score 0.
4. *Tie at the cut-off* between a labeled and an unlabeled room.
5. *No keyword matched* (keyword baseline only: a uniform prior).
6. *Top room not labeled, but the model gives a reason* (label-sensitive: the labels name fewer
   rooms than the model's rationale argues for; a judgement, not a measurement).

### gemini_full (6 failures)

- *Relational, tie between the door neighbours (score 0.50):* e1_28 (E = LR 0.450; labeled LR),
  e1_30 (K = LR 0.450; labeled LR).
- *Tie (0.50):* e1_26 (LR = B1 0.300; labeled B1, B2).
- *Label-sensitive (score 0):* e1_05 teddy bear (LR ranked first; labeled B1, B2), e1_16
  tableware (K first; labeled D only), e1_24 "work" (LR first; labeled B1, B2).

### gemini_names_only (9 failures)

- The same six as gemini_full, plus *relational, wrong neighbour (score 0)*: e1_31 (E and K
  chosen, expected LR), e1_33 (LR chosen, labeled K; constraint LR instead of K, LR), e1_36 (E
  chosen, expected LR). These three are right with the scene graph.

### keyword (12 failures)

- *No keyword matched (uniform prior; scores 0.17 to 0.50):* e1_16, e1_22, e1_23, e1_24, e1_26,
  e1_27.
- *Relational (the baseline ignores the constraint and ranks by the named object):* e1_28, e1_31,
  e1_32, e1_35, e1_36 (score 0), e1_29 (0.67, a three-way tie LR = B1 = B2).

### ollama_full (32 failures)

- *No answer:* e1_29, e1_32 (invalid output after 1 pass).
- *Relational, entry hall first (score 0):* e1_28, e1_30, e1_31, e1_33, e1_36.
- *Entry hall first (score 0), 19 commands:* e1_01, e1_04, e1_07, e1_08, e1_09, e1_12, e1_16,
  e1_17, e1_19, e1_20, e1_22, e1_23, e1_24, e1_25, e1_26, e1_27, e1_37, e1_38, e1_39.
- *Tie with E (0.33 to 0.67):* e1_05, e1_06, e1_10, e1_11, e1_14, e1_21.

### ollama_names_only (38 failures)

- *No answer:* e1_10, e1_29, e1_32.
- *Relational, entry hall first (score 0):* e1_28, e1_30, e1_31, e1_33, e1_35, e1_36.
- *Entry hall first (score 0), 26 commands:* e1_01 to e1_09, e1_12 to e1_21 (that is e1_12,
  e1_13, e1_14, e1_15, e1_16, e1_17, e1_18, e1_19, e1_20, e1_21), e1_22, e1_23, e1_24, e1_26,
  e1_27, e1_38, e1_39.
- *Tie with E (0.33 to 0.50):* e1_11, e1_25, e1_37.

In both Ollama runs every command with a score of 0 has E ranked first, and E is not labeled
plausible for any command, so those answers cannot score on top-1.

### Which failures are shared

- **Failed in all five non-uniform methods (top-1 below 1):** e1_16 (find some tableware), e1_24
  (I need to get some work done), e1_26 (my child wants something to cuddle), e1_28 (check the
  room next to the kitchen for a cup). Their labels: e1_16 D only; e1_24 B1, B2; e1_26 B1, B2;
  e1_28 LR only (while the expected constraint also contains E).
- **Correct (top-1 = 1) in all five non-uniform methods:** only e1_34 (check the kitchen for a
  bottle).
- gemini_names_only fails everything gemini_full fails (6) and three more (e1_31, e1_33,
  e1_36), all relational.
- Failed by gemini_full but not by keyword: e1_05, e1_30. Failed by keyword but not by
  gemini_full: e1_22, e1_23, e1_27, e1_29, e1_31, e1_32, e1_35, e1_36.
- ollama_full is correct on seven commands (e1_02, e1_03, e1_13, e1_15, e1_18, e1_34, e1_35);
  ollama_names_only on one (e1_34).

## 4. Caveats

- **One run per method, n = 39.** There are no repeated runs, so there is no estimate of
  run-to-run variation, and no confidence intervals were computed. One command is worth
  1/39 = 2.6 percentage points of top-1.
- **Labels.** Written by Ansh and reviewed by Kristika (two label files, one per labeler, were
  reconciled into `e1_labels_final.csv`, D-118 and D-122). The agreement between the two label
  files is not in any result file. Labels are a judgement of "plausible in an ordinary home":
  e1_16 labels only D for tableware, e1_05 and e1_24 only the bedrooms, which is stricter than
  some of the model answers that were scored as misses.
- **The keyword baseline is not independent of the labels.** The keyword table
  (`configs/keyword_rooms.json`, D-112) was written by the same people who wrote the labels, so
  its 76.9% top-1 partly measures agreement between two things the same people wrote. Its explicit
  commands score 100%; its failures are the commands with no keyword and the relational ones.
- **Ollama 8B scored below the uniform baseline:** top-1 26.9% (full) and 6.0% (names only)
  against 37.2%; top-2 62.0% and 37.6% against 62.6%. The result files show the cause: it ranks
  the entry hall first (24 and 32 commands with a score of 0), a room never labeled plausible, and
  5.1% and 7.7% of its answers were invalid. This is a result for this model, prompt and
  settings, not a general statement about local models.
- **Entry hall.** E is never labeled plausible; in E2/E3 no target is placed in E either (D-161).
- **Cause labels are mine.** The causes in section 3 were assigned by rule from the failure files;
  no second person checked them, and "label-sensitive" is a judgement.
- **Latency** depends on the network (Gemini) and on the machine (Ollama); the machine is not
  recorded in the result files.
- **Missing from the result files:** the labeler agreement, confidence intervals, the reasons of
  the invalid-output rows (in `calls.jsonl`), the machine of the Ollama run, and per-type latency.
