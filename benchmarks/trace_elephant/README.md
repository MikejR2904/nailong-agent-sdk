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
whose turns add up to most. `results/answers.jsonl` holds the paid answers: copied to LEDGER, it gives the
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
