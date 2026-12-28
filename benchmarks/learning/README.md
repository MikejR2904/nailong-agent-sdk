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
