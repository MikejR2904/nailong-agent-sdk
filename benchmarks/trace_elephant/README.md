# Where did a real failure begin? Records only, on TraceElephant

[TraceElephant](https://arxiv.org/abs/2604.22708) holds 220 failed runs of three agent systems that
this project did not build. People marked the agent and the step where each failure began. This
benchmark writes the runs into the SDK's own records and asks what those records say, without a
model and without the right answer to the task.

The data is not in this repository. It is `TraceElephant/TraceElephant` on Hugging Face (CC BY 4.0,
revision `a78a57cdcdf74a080b1bec0f56f85228d86acbac`). Only the 440 JSON files are needed, not the
screenshots. Two runs have no marked step, so 218 are scored.

    python -m benchmarks.trace_elephant.score DATA RECORDS [--held-out]

## Rules

| Rule | The turn it names |
| --- | --- |
| `ANSWER` | the first to state the final answer when nothing shown to the model held it (`locate_text`) |
| `REPEAT` | the first time an agent did something it later did again |
| `FAILED` | the first whose call came back with an error |
| `EDIT` | the first change to a project file that is not a test or a script to reproduce the problem |

The runs were split by a hash of their name. The rules were written while looking at the 108
development runs, and all 64 orders of them were scored there. The best, `EDIT`, `FAILED`, `REPEAT`,
`ANSWER`, was fixed in `choice.py`, and the other 110 runs were then scored once, on 27 December 2026.
The regular expressions were not changed afterwards.

## Result

| | right step, development | right step, held out | right agent, held out |
| --- | --- | --- | --- |
| A step picked at random | 5.5% | 6.3% | |
| The middle step | 10 of 108 | 9 of 110 | 54 of 110 |
| Always step 9 (the most common in development) | 12 of 108 | 7 of 110 | 70 of 110 |
| **Records only** | **24 of 108** | **16 of 110 (14.5%, 95% interval 9.2 to 22.3%)** | 62 of 110 |

- It named a step in 82 of the 110 held-out runs and said nothing in the other 28. When it named one it
  was right 20% of the time.
- The development figure (22%) was too good, because the order was picked on it. Use the held-out one.
- It does not name the agent better than a fixed step does.
- By system, held out: SWE-agent 6 of 20, Captain 7 of 42, Magentic-One 3 of 48.
- The four rules together name 1.3 steps a run, and the marked step is among them in 23 of 110 runs.
  As many random steps would hold it in 6.4. One step either side: 35 of 110, against 17.4.

The paper's best method, which reads the trace with a model, finds the step in about 28% without the
right answer and 33% with it. Another [study](https://arxiv.org/abs/2612.08485) reports 8.5% for rules
alone on a different set. The sets differ, so these are a guide and not a comparison.

So records alone are not a diagnosis of a real failure. They are better than chance and narrow the
search. The structural part of the SDK's attribution (a failed check, a refused call, a lost handoff)
finds nothing here, since these runs came without checks.

## A ranker that learns from labelled failures

    python -m benchmarks.trace_elephant.learn DATA RECORDS [--held-out]
    python -m benchmarks.trace_elephant.everything DATA RECORDS

`learned.py` describes each turn by what the records say of it: whether its call failed, whether the same
action comes back later, whether the text gives up or claims a finding, what a tool was told to do, and
what the four rules name. A linear ranker learns from marked failures which of these go with the origin.
It calls no model and is not given the right answer to the task.

| | right step | right agent |
| --- | --- | --- |
| Held-out half, fitted on the 108 development runs | 26 of 110 (23.6%, 16.7 to 32.4%) | 81 of 110 (73.6%) |
| All 218 runs, each ranked by weights fitted on about 182 others | 30.6% | 70.3% |
| The same, no question in both parts | 30.7% | 71.1% |
| [CHIEF](https://arxiv.org/abs/2602.23701), not given the answer, 218 runs | 28.4% | 66.4% |
| CHIEF, given the answer, 218 runs | 32.1% | 72.0% |
| [TraceElephant](https://arxiv.org/abs/2604.22708)'s Dynamic Agentic, given the answer | 33.3% | 66.7% |
| [LEAF](https://arxiv.org/abs/2612.12514), given the answer, learned from 64 runs, tested on 65 | 33.8% | 69.2% |

[ReCast](https://arxiv.org/abs/2610.11334) also learns from labels, taken from a separate set of about the
same systems. It reports the step only, on Captain and Magentic-One: 35.7% and 27.0%, about 31% together.
On those two systems this ranker gets about 34% and 23%, about 29% together. **It does not beat ReCast.**

- The marked step is among its first three in 50% of runs and among its first five in 63%.
- More labelled runs help: 20.6% when fitted on 45, 26.3% on 90, 30.6% on 182.
- **It does not carry over to a system it has not seen.** Fitted on the other systems, it finds the step in 20%
  of Captain runs, 9% of Magentic-One and 11% of SWE-agent. It needs marked failures of the system it
  is used on.
- The comparison is not on equal terms. The ranker and LEAF learned from labels of this benchmark;
  CHIEF and Dynamic Agentic did not. The lead over 28.4% is about five runs of 218, which is within chance.
- The settings were chosen inside the development half from thirteen tried there (33.7 of 108 on average), and then
  fixed. The held-out half had already been used once, for the four rules above. The figures over
  all 218 runs reuse the development runs the settings were chosen on, so they lean high.

## Learning from Who&When as well

    python -m benchmarks.trace_elephant.whowhen SOURCE WW_DATA
    python -m benchmarks.trace_elephant.both_sets TE_DATA TE_RECORDS WW_DATA WW_RECORDS FIRST

[Who&When](https://arxiv.org/abs/2505.00212) has 184 labelled failures of Captain-style teams and
Magentic-One (Hugging Face `Kevin355/Who_and_When`, revision `59b9fcba`). `signs.py` describes each turn
more fully and `both_sets.py` learns from both sets. 127 of the 218 TraceElephant runs share a question with
Who&When, so a run is never ranked by weights that saw its question. The task's answer is not used.

| | right step | in the first five | right agent |
| --- | --- | --- | --- |
| TraceElephant, 218 runs | 30.9% (63, 68 and 71 runs in three ways of making the folds) | 70.5% | 69.7% |
| TraceElephant, held-out 110, third look | 27 (24.5%) | 75 | 76 |
| Who&When, 182 runs | 35.7% | 83.5% | 58.2% |
| Who&When, held-out 90, first look | 36 (40.0%) | 74 | 52 |

`both_sets.py` makes the folds one way, the lowest of the three: 63 of 218 (28.9%) and 65 of 182 (35.7%).

- **It does not beat the best published step results.** Who&When: CHIEF without the answer 40.5%; ReCast 45.4% on the
  Captain-style runs and 33.3% on the others, against 40.9% and 24.7% here. TraceElephant: see the table above.
- The first place did not improve on `learned.py` (30.6%). The first five did, from 63% to 70.5%.
- About 35 variants were tried on the development halves: more weight on either set, trees, boosting,
  word counts, sentence vectors of a small model kept on this PC, the task's right answer, and sums of
  these. All stayed between 11 and 34 of 108, the best ones between 31 and 34. Differences that small are chance.
- Two runs of each set have no usable label and are left out.

## A model weighs the first eight

    python -m benchmarks.trace_elephant.picker DATA RECORDS SCORES LEDGER LIMIT

SCORES is the file `both_sets.py` writes. For each run, one question to MiniMax M3.1 Flash holds the task, its
right answer where the dataset has one, every turn in one line and the ranker's first eight in full. The
model gives each a chance, which is added to the ranker's own with equal weight. The agent named is the one
whose turns add up to most. `results/answers.jsonl.gz` holds the paid answers: unpacked to LEDGER, it gives the
same results again without a paid call, except for the few questions that never got an answer.

| Right step | runs | here | CHIEF | ReCast | other |
| --- | --- | --- | --- | --- | --- |
| TraceElephant, all | 218 | **39.4%** (86, 33.2 to 46.1%) | 32.1% | | Dynamic Agentic 33.3%, LEAF 33.8% on 65 |
| its held-out half | 110 | **41.8%** (46) | | | |
| Captain, GAIA | 73 | **43.8%** | 31.5% | | |
| Captain, AssistantBench | 12 | 58.3% | **66.7%** | | |
| Magentic-One, GAIA | 74 | **33.8%** | 29.7% | | |
| Magentic-One, AssistantBench | 15 | **40.0%** | 26.7% | | |
| SWE-agent | 44 | **36.4%** | 29.5% | | |
| Captain together | 85 | **45.9%** | | 35.7% | |
| Magentic-One together | 89 | **34.8%** | | 27.0% | |
| Who&When, all | 182 | 43.4% (79, 36.4 to 50.7%) | **44.6%** | 41.6% | LEAF 50.9% on 55 |
| Captain-style | 124 | 50.0% | **51.6%** | 45.4% | |
| Magentic-One style | 58 | 29.3% | 29.3% | 33.3% | **FAMAS 41.4%** |

| Right agent | here | CHIEF |
| --- | --- | --- |
| TraceElephant | **75.7%** | 72.0% |
| Who&When | 66.5% | **77.0%** |

[Soap](https://arxiv.org/abs/2610.13105) (found on 28 December, after this table) reports, averaged over three small test splits
and without the task's answer or step labels, up to 42.6% on Captain, 30.4% on Magentic-One, 47.6% on the Captain-style runs of
Who&When and 34.5% on the others. It is the closest rival on TraceElephant: about 36% over the two systems, against 40.2% here.

CHIEF is given with the task's answer, as here. ReCast's figure for all of Who&When is worked out from its two parts.

- **TraceElephant: the highest step result among the papers read here. Who&When: not.**
- The wording and the weight were fixed on the 108 development runs, where three wordings and eight weights were tried. The
  model stage then saw the held-out half once. The ranker had been scored on that half three times before.
- The lower end of the range, 33.2%, touches the best published figures. They come from other samples and
  models, so this is a lead in the numbers and not a proof.
- It learned from labels, as ReCast and LEAF did and CHIEF and Dynamic Agentic did not. Both datasets are public, so any
  model may have seen them in training. That holds for the published methods too.
- On SWE-agent the model added nothing: 16 of 44 with it and without it.
- A second wording made for Who&When gave 44 of 92 on its development half against 39, but 37 of 90 on its held-out
  half against 40. It is not used.
- 17 TraceElephant and 5 Who&When runs got no usable answer; the ranker's order stands there.
- All calls, trials included, cost 1.00 dollars. One pass over the 218 runs costs about 0.34.

## Why Who&When is lost, and what is wasted

Worked out from the paid answers, without new calls. Both halves of both sets are looked at here, so nothing
in this part is a test.

- **Long web runs.** Of the 58 Magentic-One style runs, 12 of the 19 with at most 20 turns are right, and 5 of the 39
  longer ones. In 19 of the 58 the marked turn was not among the eight shown.
- **Inherited plans.** Every Captain-style run opens with a message that repeats the plan its author was handed. The
  model blamed that first turn 28 times and was right 16 times. The annotators usually marked later work.
- **Neighbours.** The marked turn was always among those shown in Captain-style runs. Of the 62 misses, 27 are one turn away.
- **Agents.** The agent is wrong mostly because the turn is.
- **Weights.** Weights learned for the two opinions, or for the model's certainty, did no better than adding them up.
- **Waste.** 124 calls ended without an answer and took 0.37 of the 1.00 dollars. Cut off at 1,500 tokens, with no second
  try, and asked only where the ranker gives no TraceElephant turn a chance of one half, the same answers give 85 and 81
  right instead of 86 and 79, for 0.43 dollars at list price instead of 0.75.

`lean.py` acts on this: up to 20 candidates in long runs in the same room, no candidate listed twice, and a line on inherited
plans. The marked turn is then among those shown in 51 of the 58 Magentic-One style runs instead of 39, and in 375 of all
400 instead of 341. The questions are a quarter shorter.

## How high the score can go

- The labels limit it. Before they talked it over, the annotators of TraceElephant agreed on the step with a Krippendorff's alpha of
  0.64. In [MP-Bench](https://arxiv.org/abs/2603.25001), 56% of the steps marked as failures were marked by one annotator of three.
- The first three steps hold the marked one in 59.2% of the TraceElephant runs and 72.5% of the Who&When runs.
- Sorted by the chance given to the first choice, the surest 40% of Who&When runs are right in 66.7%, and the surest 40% of
  TraceElephant runs in 50.6%. These shares were read off after the fact, over both halves.
- [Who&When Pro](https://arxiv.org/abs/2607.09996) plants one error in a run that had succeeded, so its label is known and not judged.
  The best model there finds the step in 73.9% of text runs.

## The leaner question and two models: no gain

`lean.py`, asked of all 200 development runs. `results/lean_answers.jsonl` holds the answers; everything cost 0.24 dollars.

| Right step | TraceElephant, 108 | Who&When, 92 | both, 200 |
| --- | --- | --- | --- |
| The question of `picker.py`, MiniMax | **40** | 39 | **79** |
| Leaner, MiniMax | 37 | 40 | 77 |
| Leaner, DeepSeek V4.1 Flash | 34 | 39 | 73 |
| Leaner, both models | 33 | **44** | 77 |

- No difference here is larger than chance: against the first row, both models together gain 11 and lose 6 on Who&When
  (p = 0.33), and gain 6 and lose 13 on TraceElephant (p = 0.17). `picker.py` stays the method.
- Showing the marked turn more often (186 of 200 runs instead of 168) did not make it the one chosen.
- Cut off at 1,500 tokens, MiniMax gave no usable answer in 63 runs, most of them long ones.
- **The models agree with each other more than with the labels.** Where both answered (133 runs) they named the same turn 100 times,
  and that turn was the marked one 38 times. In 60 of the other 62 the marked turn had been shown to them.
- Some of these labels contradict their own reason. `gaia_task_6` is marked at turn 1, where the team is put together, for
  relying on Genius.com, which happens in turn 7. How many of the 62 are like this has not been counted.

## A different design: judge every turn, then follow the mistakes back

`judged.py`. The model first says what the run had to achieve, then calls every turn sound, harmless, wrong by itself, or wrong
because of an earlier one. A fixed rule names the earliest turn that is wrong by itself, was never repaired and leads through the
links in the records to the end of the run.

Written down on 28 December before any scored answer was seen: one run over the 200 development runs, with the model `picker.py`
uses; the measure is the right step, against 79 of 200 for `picker.py`; no change to the prompts or the rule afterwards. Only the
answer format was looked at before, on eight runs of the other half. `judged.py` began with sha256 `7e62a03e5f45cbcf` at that moment.

**It lost clearly.** `judged.py` was not changed afterwards. The run cost 0.48 dollars.

| Right step | TraceElephant, 108 | Who&When, 92 | both, 200 |
| --- | --- | --- | --- |
| `picker.py` | **40** | **39** | **79** |
| `judged.py` | 17 | 32 | 49 |

- On TraceElephant it gained 5 runs and lost 28 (exact sign test, p = 0.00007). On Who&When it gained 9 and lost 16 (p = 0.23).
- The verdicts are the weak part, not only the rule. The marked turn was called wrong by itself in 108 of 200 runs, sound in 53,
  inherited in 21, harmless in 14, and was not judged in 4. So no rule over these verdicts could pass 54%.
- About four turns a run were called wrong by themselves, and nothing in the verdicts says which one people marked. Taking the one
  the ranker likes most would have given 60, worked out after the fact and still below 79.
- The two differ in more than their design. `picker.py` also has the ranker, a guide to how people mark, and more thinking per
  question. A stronger model might judge turns better; that was not tried.

## Can the blame be learned, and what is left to gain?

Worked out on 28 December from saved answers, without a paid call, after the results above were known.

- **Learning which verdicts to trust does not pass `picker.py`.** Weights fitted on other questions, given the ranker and the
  verdicts of `judged.py`, find 66 to 72 of 200, against 61 for the ranker alone. With every answer paid for so far they find 78 to
  81, against 79.
- **More labelled failures help, slowly.** Fitted on about 83, 171, 255 and 347 runs, the ranker alone finds 50, 58, 63 and 67 of
  the 218 TraceElephant runs. On Who&When it goes from 59 to 65 of 182.
- **What is left is mostly the choice among three.** On the development half, 131 runs are unsure (first choice below 0.7). In 74 of
  them the marked turn is among the first three, and it is the first in 40. With a perfect choice there the method would find 113 of
  200, or 56.5%.

`closest.py` is built for that choice: a stronger model compares only the first three turns of an unsure run, in full.

## A stronger model on the first three turns: no clear gain

One run with GLM-5.3 on the 131 unsure development runs, with the prompt fixed beforehand and tried only for its format on four
runs of the other half. It cost 0.45 dollars; `results/closest_answers.jsonl` holds the answers.

| Right step | TraceElephant, 108 | Who&When, 92 | both, 200 |
| --- | --- | --- | --- |
| `picker.py` | 40 | 39 | 79 |
| with `closest.py` | 41 | 41 | 82 |

- 15 runs were gained and 12 lost (exact sign test, p = 0.70). The right agent, on the unsure runs, went from 92 to 88.
- Where the marked turn was among the three it was shown, the model chose it in 38 of 73. One in three would be chance.
- It was no better when certain: with a chance of 80% or more on one turn it was right in 18 of 59.

## Runs with a planted error: Who&When Pro

[Who&When Pro](https://arxiv.org/abs/2607.09996) plants one error in a run that had succeeded, so the right step is known.
`whowhen_pro.py` reads its 6,257 text runs from the
[authors' copy](https://huggingface.co/datasets/Leoxx/whowhen_pro) (`data/text.jsonl`, 76 MB) and leaves out the fields that say
which turn was planted. `planted_score.py` fits the ranker and scores it on runs about other questions; no model is called. Four
runs have no turn with the marked number and are left out.

| Right step, 6,253 runs | share |
| --- | --- |
| Any turn / the first / the last, nothing read | 28.9% / 14.4% / 49.4% |
| Ranker fitted on TraceElephant and Who&When only | 45.9% |
| Ranker fitted on Pro without the system being scored | 49.6% |
| **Ranker fitted on Pro, other questions** | **84.7%** |

- **Published:** the best model asked directly finds 73.9%. ReCast reports 91.4% on a test part of 1,251 runs, trained on the rest.
  The runs scored are not the same as ours.
- **Most of this is not understanding.** The heaviest weights say that the planted turn has new words, holds less code and is unlike
  the turns beside it. Planted text looks different from the text around it. On a system it was not fitted on, the ranker does no
  better than naming the last turn.
- Length matters: 95% with fewer than 5 turns, 76% with 5 to 9, 58% with 10 to 19, 62% with 20 or more.
- **It does not carry over.** Adding these runs to the training, at three weights, gives 65 to 68 of 218 on TraceElephant instead
  of 64, and 62 to 65 of 182 on Who&When instead of 65.
- The second and third rows, the lengths and the last point come from a faster script that is not kept here.
- So this set does not settle whether the design or the labels limit the score on real failures.

## Does it know why, and not only where?

The model's explanation in 29 runs (13 TraceElephant, 16 Who&When, drawn without looking at the result) was read against the
annotators' reason on 28 December. One reader, who saw both, so this is a rough check and not a measurement.

| | same mistake named | partly | different | runs |
| --- | --- | --- | --- | --- |
| Right step | 15 | 2 | 1 | 18 |
| Wrong step | 5 | 1 | 5 | 11 |
| All | 20 | 3 | 6 | 29 |

- The draw was lucky: the step was right in 62% of it, against 41% overall. Weighted to 41%, the same mistake is named in about 60%.
- In 5 of 11 misses the mistake was the right one and only the turn differed, by one or two.
- The explanation is the model's. The ranker, which adds much of the score, reads signs and has no reason to give.
- The model was given the right answer to the task, which makes explaining easier than in real use.

### Are the explanations true to the run?

All 378 saved explanations with a usable answer were compared with the records, without a model. Of the 656 passages they put
in quotation marks, 481 (73%) stand in the run word for word, letter case and punctuation aside. The rest are shortened,
reworded, taken from the correct answer or made up; this count cannot tell which.

Quoting the blamed turn did not make the blame right: 44% on TraceElephant and 43% on Who&When, against 41% and 44% over all
these runs. A true quote therefore makes an explanation checkable, and does not by itself find the cause.

`check_cause` in the SDK now asks for the wrong words, the quotes and the wrong result, checks each against the recorded
turns.

### A test of checked explanations with a real model

`checked.py`. Written down on 28 December before the first paid call:

- 15 development runs from each set, none of whose labels were read for the 29 explanations above. The model is not given the
  task's correct answer. The ranker still picks the eight turns shown in full.
- Three tries: the first claim; where the check does not support it, a second told what did not hold; and, from the same first
  claim, a second only asked to look again.
- Each reason is graded against the annotators' as the same mistake, partly the same, or different, with the try hidden and the
  order shuffled. One grader. A claim that could not be read counts as different.
- What counts is how many of the 30 name the same mistake: told against first, and told against only asked. The right step is
  reported next to it. With 30 runs only a large difference can show.

**Result, 28 December, $0.11.** `results/checked_reasons.json`. The check supported none of the 29 first claims that could be
read, so all 29 were tried again.

| of 30 | first claim | told what did not hold | only asked to look again |
| --- | --- | --- | --- |
| Same mistake | **14** | 10 | 13 |
| Partly | 7 | 10 | 9 |
| Different or no claim | 9 | 10 | 8 |
| Right step | 9 | 6 | 7 |
| Contradicted, or the words came from an earlier turn | 14 | 6 | 13 |

- The feedback made the claims fit the records better and the reasons no better. Four runs lost the right reason and none
  gained it (p = 0.13), so it may do harm and is unlikely to be a large help.
- The check does not tell right reasons from wrong ones either: 7 of the 14 first claims it faulted named the same mistake, and
  7 of the 15 it left open.
- The second try was therefore taken out of the SDK. `check_cause` stays, as a check of whether an explanation is true to the
  records.
- One grader, who also built the check. The tries were hidden, but some of the texts were nearly the same.

## Judging a blamed turn again from what it was shown

`recheck.py`. In `benchmarks/blame_replay` a blamed turn is judged again from only what it had been shown, and then tested by
replaying. The first part needs no replay, so it can be tried here. The second was not: it needs the
teams themselves, with their tools and web pages, and the saved files alone cannot be run again. So no cause is proven on these sets.
TraceElephant's authors say its environments can be reproduced with their own code, which was not tried.

Written down on 28 December before any answer was seen, except for the answer format on three Who&When Pro runs:

- Who&When Pro: 80 text runs drawn by chance. MiniMax M3.1 Flash reads the run, without the task's answer, and names a turn. Three
  judges see that turn and what it was shown, not the later turns. When two find it sound, the reader names another, up to four.
- TraceElephant: the 108 development runs, in the order of `picker.py`. The held-out half has been used too often.
- Counted: the right step before and after, on the same runs, with an exact sign test.
- At most 0.19 dollars for each set (raised from 0.12 after the three trial runs showed the price). If the limit is reached, the set is not scored in part.
- We expect a gain on Pro, where the planted turn is wrong by itself. On TraceElephant we expect little: judging turns one by one did
  badly there before (`judged.py`), and people mark some turns that were sound when they were made.

**Result: no real gain.** Both sets reached the limit before every run was finished, so against the rule above the finished runs
are scored: 78 of 80 and 74 of 108. Runs with many fallen blames are the ones cut off. Spent: 0.37 dollars.

| Right step | first blame | after judging again | gained / lost |
| --- | --- | --- | --- |
| Who&When Pro, 78 runs | 62 (79.5%) | **63 (80.8%, 95% interval 70.7 to 88.0%)** | 1 / 0 |
| TraceElephant, 74 development runs | **28 (37.8%)** | 25 (33.8%) | 1 / 4 |

- On Pro the judges do tell turns apart: they found 10 of 66 right blames sound, and 34 of 44 wrong ones. But when a wrong blame
  fell, the reader seldom named the right turn next.
- On TraceElephant they do not: 16 of 34 right blames and 57 of 102 wrong ones were found sound. It should not be used there.
- By length, on Pro: 46 of 46 with fewer than 5 turns, 14 of 24 with 5 to 9, and 3 of 8 with more. Long runs are the open problem.
- The reader learned nothing from labels. The best model asked directly in the Pro paper finds 73.9%, on other runs and perhaps
  asked differently, so this is not a win. ReCast, trained on the set, reports 91.4%.

## Near the right turn, but not on it

Worked out on 28 December from saved answers of `picker.py`, over both halves, without a paid call. Not a test.

| Who&When | exact turn | within one turn | within three | marked turn among those compared |
| --- | --- | --- | --- | --- |
| `picker.py`, 182 runs | 43.4% | **61.0%** | **78.6%** | 89.6% |
| [DeFA](https://arxiv.org/abs/2610.01256) with GLM-5.2, 184 runs | **52.7%** | 57.1% | 71.7% | 83.2% |

- The shortlist is not what is missing; the choice within it is. `picker.py` learned from labels and is given the task's answer; DeFA
  used a stronger model and does not say whether it was given the answer. So the rows are not a fair race.
- DeFA shows its last question how each error reached the later turns. Without those links, over the same turns, it finds 40.2%.
  `picker.py` shows no links. `judged.py` had links but let a fixed rule decide from them.
- On TraceElephant `picker.py` is within one turn in 50.9% and within three in 70.6%. DeFA was not scored there.
- By length, TraceElephant finds 17 of 55 with 40 turns or more, and Who&When 2 of 26.

## Showing the last question how each error travelled

`paths.py`. The shortlist is that of `picker.py`. For each turn on it the model first says what wrong thing the turn brought in, who
used that later and whether it was corrected. Then it reads the listed turns in fuller text and says which one could have been done
right and would have saved the run: once with these error paths and once in the same words without them.

Written down on 28 December before any scored answer was seen. Only the format was tried, on 12 runs of the other half.

- The 200 development runs, once, with MiniMax M3.1 Flash. Nothing in `paths.py` is changed afterwards.
- **Do the paths help?** The right turn with them against without them, on the same runs, with an exact sign test.
- **Is it better than `picker.py`?** The same, against its 79 of 200. It takes its place only if it finds more and the chance of
  such a difference by luck is at most 5%.
- An unreadable answer leaves the ranker's order, as in `picker.py`. If the limit is reached, only finished runs count.
- At most 1.00 dollars, trials included.

**Result: no gain.** `paths.py` ran once, unchanged, sha256 `fde6aebbb74e9ace`. It cost 0.63 dollars with the trials.
`results/paths_*.json` holds every error path and both answers. All 200 runs finished.

| Right turn | TraceElephant, 108 | Who&When, 92 | both, 200 | within one turn |
| --- | --- | --- | --- | --- |
| `picker.py` | **40** | **39** | **79** | 111 |
| Fuller text, without paths | 39 | **39** | 78 | **114** |
| Fuller text, with paths | 36 | 37 | 73 | 110 |

- With the paths 12 runs were gained and 17 lost against the same question without them (p = 0.46), and 14 gained and 20 lost
  against `picker.py` (p = 0.39). No difference is larger than chance, and none points the hoped-for way. `picker.py` stays.
- This does not repeat DeFA's 12.5 points. DeFA used stronger models, more steps to build its links and another shortlist, so this
  says that its idea did not help here, not that it is wrong.

What the saved paths show, looked at afterwards and so not a test:

- **The paths often point one turn away from the marked one.** Of the 168 marked turns on the shortlist, the tracer called 67 an error
  of their own, 74 taken over from an earlier turn, and 21 not wrong; 6 were not judged. In 38 of the 74 the last question then
  named the earlier turn.
- **Both often tell the same story.** In a sample of 14 of those 74, the experts mostly marked the turn that stated the wrong thing as
  fact, while the tracer went back to the turn that had failed to find it out.

## Do we name the same mistake when the turn is wrong?

Written down on 28 December before any of the pairs below was read.

- 60 of the 121 development runs where `picker.py` names the wrong turn, and 20 of the 79 where it names the right one, drawn by
  chance among those with a saved explanation. They are mixed, and every turn number is taken out of both texts.
- For each, the model's explanation is compared with the experts' reason: **same** (the same wrong claim, choice, edit or omission),
  **partly** (the same part of the work, but another fault in it, or only one of two named faults), **different**, or **vague** (the
  experts' reason does not say enough to compare).
- Only then are the turns uncovered, and each miss is sorted by why it missed, from the records.
- One grader, a language model, who also built the method. A second reader should check a sample before the numbers are relied on.
- Counted: the share graded same, with a 95% range, and how often the grades of the 20 right ones agree with their turn.

**Result: in 23 of the 60 misses (38%, range 27% to 51%) we name the same mistake as the experts.** `results/graded_reasons.json`
holds every grade and why each turn was missed.

| | same | partly | different | vague |
| --- | --- | --- | --- | --- |
| Wrong turn, 60 | 23 | 22 | 11 | 4 |
| Right turn, 20 | 13 | 4 | 2 | 1 |

| Why the turn was missed | runs |
| --- | --- |
| Another fault of the same run, or only partly the same one; ours comes later | 17 |
| Another fault of the same run, or only partly the same one; ours comes earlier | 14 |
| Same mistake: we name where it was made, the experts mark a turn that repeats it | 7 |
| Same mistake: the experts mark its first attempt or the plan for it, we name a later one | 7 |
| Same mistake: we name the turn that led to it, the experts mark the turn that commits it | 3 |
| The model had the marked turn, but the ranker overruled it (5 same, 1 partly, 1 vague) | 7 |
| The experts' reason is too vague to compare | 3 |
| The experts' reason does not describe the turn they marked | 2 |

- **About half the misses, 31 of 60, are a choice between several faults of one run.** We name a different one from the experts. The
  records do not show which of them decided the outcome. Only a replay could.
- **The ranker is not the problem overall.** Over all 200 runs it took the right turn away from the model 9 times and gave it 13 times.
- **The grades are rough.** Even with the right turn named, only 13 of 20 explanations were graded same, so 38% is to be read against
  65%, not against 100%. The difference between the two could be chance (p = 0.07, Fisher's exact test).
- The hiding was not perfect: a few bare turn numbers were left in the texts. The reasons for missing were sorted with the turns in
  view, by the same grader. No second reader has checked any of it.

**What follows from it.** One answer per run cannot be right for a run with several faults. Counted afterwards from the same saved
answers, over all runs of both sets, with no new calls:

| The marked turn is among our first | 1 | 2 | 3 | 5 |
| --- | --- | --- | --- | --- |
| TraceElephant, 218 | 39.4% | 50.0% | 59.2% | 73.4% |
| Who&When, 182 | 43.4% | 62.1% | 72.5% | 83.0% |

Three turns drawn by chance would hold it in 17.8% and 38.3% of the runs. These figures are not comparable with published ones, which
allow a single answer. They say how many turns a replay would have to test.
