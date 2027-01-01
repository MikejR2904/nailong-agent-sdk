# Does the agent learn from experience?

The corpus is a set of attempts to close timing in an invented place-and-route flow. The flow obeys
five hidden rules. It is invented on purpose: a model already knows ordinary timing closure, so a
right answer on a real flow would not show that it learned anything.

| Hidden cause | What tells it from the others | What works |
| --- | --- | --- |
| A memory launches late | the path starts at a memory | `early_launch` |
| Crossing supply regions | the two ends are in different regions | `merge_regions` |
| A wide clock enable is not buffered | a clock enable with over 40 loads | `clone_driver` |
| A crowded place pushes cells apart | packing above 72% | `spread_cells` |
| The cells are weak | none of the above | `upsize_cells` |

A round has 20 past cases, four for each cause. Each names two attempts that failed and one that
worked, in a long answer that never says why in general. Then come 25 unseen tasks:

- **transfer** (15): a new block with a known cause, described in other words. It asks for the cause
  behind the cases and not for the same text.
- **trap** (10): a past block again, by the same name, with the deciding facts changed. Copying what
  worked last time is wrong.

A formula in `world.py` scores each action. No model grades another.

## Without a model

`python -m benchmarks.learning.free_arms`, 20 rounds, 27 December 2026:

| | transfer | trap |
| --- | --- | --- |
| Guess at random | 17% | 17% |
| Copy the nearest past case | 23% | 1% |
| Follow the first of five correct lessons | 40% | 33% |
| Know the five rules | 100% | 100% |
| **What the search shows** | | |
| A case with the same cause is in the first five (72% by chance) | 67% | 84% |
| The right lesson is among those shown | 100% | 100% |

Searching by words does no better than chance at finding a case with the same cause once it is
described in other words. A handful of general lessons can all be shown, so the right one is always in
front of the agent. The lessons in this table were written by hand. Whether a model can write them, and
choose among them, is what `model_arms.py` measures.

## With a model

`model_arms.py` runs the same tasks with nothing to look up, with the past cases, with notes the model
wrote on them, with lessons the model drew from them, and with five correct lessons. It calls a paid
model and stops before the next call once `--cap` is reached; one call can go over it.

One round (seed 1) with MiniMax M3.1 Flash, 27 December 2026, USD 0.74 in all:

| | transfer | trap | cost of a task |
| --- | --- | --- | --- |
| Nothing | 4/15 | 2/10 | $0.0013 |
| Past cases | 12/15 | 10/10 | $0.0083 |
| Past cases and notes | 14/15 | 10/10 | $0.0084 |
| Past cases and the model's own lessons | 14/15 | 10/10 | $0.0068 |
| Past cases and five correct lessons | 15/15 | 10/10 | $0.0043 |

- Past work helps: 6 of 25 right without it, 22 with it, and no task was right only without it.
- The arms that look something up differ by three tasks at most. One round cannot rank them.
- The model compares raw cases itself. Copying the nearest case fails, but this model did not copy.
- It found three of the five causes in one call: wide clock enables, supply regions and memories.
- Its lesson on clock enables gave 86 loads as the lowest seen and said lower ones belong to other
  causes. The real limit is 40. A block with 52 loads was then got wrong, which was right with the
  cases alone. A lesson that is too narrow can do harm.
- The traps are too easy: every arm with past cases got all ten.

Before this round, trials on seed 0 changed the setup: at first the model searched until its steps ran
out and gave no answer, so the instructions now allow three searches and the limit is eight steps.

## The harder test: several causes at once

In `mixed.py` a path has one, two or three causes. The report gives only the missing time and one fact
that misleads. A check costs 1 and shows one figure; a fix costs 4 and wins back the share of its own
cause. By rule, over 50 rounds of 12 paths:

| Way of working | closed | cost |
| --- | --- | --- |
| Try each fix in turn | 60% | 19.0 |
| Stop at the first cause found | 33% | 6.2 |
| Check everything, then fix | 100% | 13.0 |
| Stop when the causes found explain the missing time | 100% | 11.9 |

Pruning checks saves cost only as long as the causes found add up to what is missing. These are fixed
rules, not a model. `mixed_model.py` compares a model with and without the app's inquiry tools on the same
paths. It has not been run yet.

## Does it learn how to investigate?

`python -m benchmarks.learning.investigate`, 60 random flows with 12 test problems each, 1 January 2027, no
model called. A flow has ten kinds of causes and twelve checks of ten seconds to half an hour. Checks miss
causes, give false alarms or show nothing, and the scripted agent is wrong about what a quarter of them are
good for. The record comes from problems with one cause. The test problems have two or three at once.

| Way of choosing | fix takes 15 min | saved | fix takes 2 h | saved |
| --- | --- | --- | --- | --- |
| Checks as listed | 105 min | -33% | 580 min | -2% |
| Cheapest check first, as before | 79 min | | 569 min | |
| Record of 5 inquiries | 69 min | 13% | 540 min | 5% |
| Record of 10 | 66 min | 16% | 526 min | 7% |
| Record of 20 | 66 min | 17% | 516 min | 9% |
| Record of 40 | 63 min | 20% | 492 min | 13% |
| The same rule with an empty record | 104 min | -32% | 594 min | -5% |
| Record of another flow | 87 min | -10% | 581 min | -3% |
| A perfect record | 58 min | 26% | 450 min | 20% |

"Saved" is the mean over flows of the time saved against the cheapest check first; its standard error is at
most 2.6 points. With 40 inquiries 59 of 60 flows were faster with the quick fix, and 51 with the slow one.

- The gain comes from what was learned and not from the rule: with an empty record the same rule does worse
  than before. The app gives no such advice until three inquiries have ended with proof.
- It carries over from single causes to mixes that were never seen, within one flow. It does not carry over
  to another flow, where it costs time. So this is learning how to investigate one flow, and not yet learning
  that helps with any new flow.
- A first version only ordered the checks. It saved 5% with the quick fix and nothing that could be told from
  chance with the slow one. What made the difference was to work out how likely each cause is after every
  result, and so when to check again and when to act. That was decided on other random flows than these.
- Stated certainty: an agent made to be too sure had a Brier score of 0.44 as said and 0.24 once corrected
  by its own past. That shows that the correction works, not that real models are as badly off.
- When nobody listed the real cause, the questions before a conclusion named it in 88% of cases among three
  names, where chance gives 75%, and as the first name in 53%, where chance gives 25%. They always name
  some, so most of what they name is not the cause.

The flows, the noise and the agent are invented. Whether a real model follows the advice, names the kinds of
causes the same way each time and gains from it has not been measured.

## Does it learn which assumptions to doubt?

`python -m benchmarks.learning.assume`, 400 random flows, 1 January 2027, no model called, about ten seconds. A
piece of work rests on six assumptions of ten kinds. A test costs 1 to 40 minutes, a wrong one that was not
tested 10 to 240. The record holds 30 settled assumptions from each of five other flows. Whether kinds break
at like rates in different flows is the premise, and a simulation cannot show it, so it is varied. The table
gives minutes per piece of work, for the first piece in a new flow and for the mean of 15.

| What decides which to test | rates all shared: first, mean | half shared | nothing shared |
| --- | --- | --- | --- |
| Test nothing | 144, 152 | 151, 155 | 165, 155 |
| Test everything | 94, 92 | 89, 92 | 92, 91 |
| Cost and damage only, no record | 52, 52 | 54, 52 | 57, 53 |
| This flow's own record | 52, 47 | 54, 51 | 57, 48 |
| Both records, kinds ignored | 52, 52 | 55, 54 | 57, 53 |
| **Both records by kind, as in the app** | **43, 42** | **55, 50** | **59, 48** |
| The same, other flows always trusted | 42, 42 | 54, 50 | 64, 50 |
| True rates known | 39, 39 | 48, 46 | 42, 41 |

- Most of the gain needs no learning. Weighing damage against the time of a test takes about 40% less time
  than testing everything.
- If kinds carry over fully, the record of other flows saves 19% (± 7 points) on the first piece of work in a
  flow never seen. If they carry over by half it saves nothing there (-1% ± 5). If not at all it does no
  clear harm (-3% ± 4).
- The app works out from the record how far kinds carry over. Against always trusting other flows that
  saves 8% (± 6) on the first piece when nothing is shared and costs 2% (± 2) when everything is.
- A first version always trusted other flows and lost 11% on the first piece when nothing was shared. The
  change was made on other random flows than these.

So whether this helps with real projects depends on one fact that nobody has measured: do the same kinds of
assumptions break in different chip flows? `/assumptions record` collects what is needed to find out. Here the
agent also knows every assumption, its kind and its cost, and learns in the end whether each was wrong. Real
agents will miss some and guess the rest.

## A planted lesson: which signal tells that it did harm?

`planted.py` gives the agent one lesson that is right, wrong, too narrow or outdated, and compares four
signals with the truth. The readers are scripted, so whether one follows the lesson is known; no model is
called. 27 December 2026, 40 trials for each cell:

| Signal | points at the lesson when it caused mistakes | points at it when it did not |
| --- | --- | --- |
| It was shown | 100% | 100% |
| The agent said that it used it | 33% | 45% |
| Its words came back in the answer | 67% | 18% |
| Left out, 3 runs each way | 0% | 2% |
| Left out, 5 runs each way | 25% | 6% |
| Left out, 10 runs each way | 40% | 0% |
| Left out, 20 runs each way | 75% | 2% |

- The first three rows depend on the mix of five readers chosen here and say nothing about real models.
- Leaving the lesson out rarely blames a lesson that did nothing, but it needs many runs. The agent alone
  is right 30% of the time here, so without the lesson it still fails 70%. Where it does better alone, fewer
  runs are enough.
- With the same lesson stored twice, leaving out one copy never showed an effect. Leaving out both did in 40%
  of trials with ten runs. Items that say the same thing have to be left out together.
- Every trial asks one recorded request again and does not redo the whole task. That is cheap and shows what
  the lesson did to that one answer.

There is no paid version yet.

## Limits

- One invented flow with five causes that never overlap is easier than a real one, where causes mix.
- The two wordings are templates, so the traps and transfers vary less than real reports do.
- In the app a person decides on a lesson. The benchmark accepts each one that passes the checks.
