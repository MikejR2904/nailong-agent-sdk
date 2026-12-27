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
model and stops before the next call once `--cap` is reached; one call can go over it. It has not been
run yet.

## Limits

- One invented flow with five causes that never overlap is easier than a real one, where causes mix.
- The two wordings are templates, so the traps and transfers vary less than real reports do.
- In the app a person decides on a lesson. The benchmark accepts each one that passes the checks.
