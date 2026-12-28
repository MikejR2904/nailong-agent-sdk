# Can replaying show where a failure began, with a real model at work?

A model works through a small sizing task in five steps: find the worst case, note an unrelated figure, work out what is
missing, how many parts that takes, and the plan. One finding is replaced by a mistake that spoils the plan, and the
unrelated figure by a slip that does no harm. So the true origin is known.

Without a paid call, with a stand-in that does every step right:

    python -m benchmarks.blame_replay.real_model LEDGER OUT 0 12 0 12

## Written down before the first paid call, 28 December 2026

- 12 tasks, four for each origin (step 1, 3 or 4), MiniMax M3.1 Flash at temperature 0.7, five replays for each question
  put to the replay. All spending together stops at 0.30 dollars. A first task is run alone to learn the cost. If the rest
  would not fit, the number of tasks is cut and nothing else.
- Counted over the runs that failed as planned:
  1. the origin named by the model alone, which reads the whole run and is told only that the plan is wrong;
  2. the origin after replaying, with the corrections the model itself proposed;
  3. the origin located without any correction, by where going on stops succeeding;
  4. the harmless slip, blamed with a right correction: it should be cleared;
  5. for origins 1 and 3, the turn that passed the mistake on, blamed with right corrections: the blame should move to the
     origin.
- A run whose replay is not trusted counts as not found.
- The mistakes are planted, happen once, and spoil short tasks a model can otherwise do. That is the easiest case for a
  replay. A good result shows that the method works with a real model going on, not that it works on failures of real teams.

Changed after one trial task and 60 single questions (0.017 dollars, inside the limit), before the 12 tasks were run: the
model reasoned at length and misread some steps because the wording was loose. Findings now carry their step number, the
steps say which earlier finding they use, and the reasoning effort is minimal. It then answered 20 of 20 steps right. The
trial task's result, a replay that was not trusted, is not counted.

## Result, 28 December 2026

`results.json`. All 12 runs failed as planned. The whole test, with the trial, cost 0.154 dollars.

| Over 12 failed runs | right | wrong turn | nothing said |
| --- | --- | --- | --- |
| The model alone | **12** | 0 | 0 |
| Replaying, with the model's own corrections | 11 | 0 | 1 |
| Replaying, with no blame and no correction | 11 | 0 | 1 |

| Replay given a wrong blame | caught |
| --- | --- |
| The harmless slip | 11 of 12 |
| The turn that passed the mistake on | 7 of 8 |

- Every miss is the same run: the model repeated its recorded steps in only 75% of tries, so the replay was not trusted and
  said nothing.
- The tasks were too easy to show a gain over the model alone, which made no mistake. What the test shows is that a replay
  never confirmed a wrong turn, and that it finds the turn without being told whom to blame.
- The mistakes were planted and made once. A mistake the model makes every time cannot be located without a correction, and
  failures that arise by themselves in longer runs were not tested.
- The free run with the stand-in found a flaw in `assess_blame` before any paid call: a run that recovers after an innocent
  turn was called unknown. It is now read as proof that the failure began later, and `locate_failure` is built on it.
