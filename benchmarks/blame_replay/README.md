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

# Failures the model makes by itself

`long_tasks.py`, `long_runs.py`. The model does 18 steps: for each of four paths it adds up three columns of 14 numbers and
picks the largest, adds up one more column that nothing uses, works out what is missing and sizes the buffers. Nothing is
planted. A program works out the right finding of every step from what that step was shown, so the turn that spoilt the
plan is known without a judge: the turn after which a faultless agent could no longer reach the right plan.

## Written down before the test runs were made, 28 December 2026

The tasks were adjusted on 16 practice tasks (seeds 1 and 2) so that the model fails often enough: a loose sentence and ties
were removed and the columns made longer. One practice failure was used to try the code. None of them count.

- Test: 48 tasks of seed 7, MiniMax M3.1 Flash at temperature 0.7 and minimal effort. The first 14 runs with a wrong plan are
  used. With fewer than 8, the test stops there. All spending, practice included, stops at 0.50 dollars.
- Every method is told the run failed. The reading methods are also told the right plan. The replaying methods can
  check a plan and run the model again.
- Methods:
  1. *replay*: ours, `locate_failure`, at most 30 replays. Its likeliest turn counts.
  2. *redrawing every turn*: after [Causal Agent Replay](https://arxiv.org/abs/2606.08275): redraw each turn and all after it
     five times, and name the last turn where this clearly helps. That paper gives no number of redraws, so five is our choice.
  3. *asking each turn again*: twice each; the first turn that differs most often. This is the first stage of ours alone.
  4. *reading once*, *turn by turn* and *by halves*: the three methods of
     [Who&When](https://arxiv.org/abs/2505.00212), in our own wording.
  5. *reading three times* and taking the most named turn, and *reading with long thought* (high effort).
- Counted: how often each names the right turn. No answer counts as wrong. Also how often ours was sure, and right when sure,
  and the cost of each.
- All methods use the same cheap model. The published ones were not run with their own code or on their own data.

## Result, 28 December 2026

`long_results.json`. 10 of the 48 runs ended with a wrong plan. The spending limit was reached after 7 of the 10
were compared, so 7 count and 3 were left out for money alone. All work together cost 0.477 dollars.

| Method | right turn, of 7 | dollars per failure |
| --- | --- | --- |
| Reading with long thought | **7** | 0.003 |
| Turn by turn | 6 | 0.005 |
| Reading once | 5 | 0.003 |
| Reading three times | 5 | 0.003 |
| **Replay (ours)** | 4 | 0.020 |
| Redrawing every turn | 3 | 0.082 if it had asked for every step |
| Asking each turn again | 3 | 0.003 |
| By halves | 1 | 0.005 |

- **Our replay did not win.** Reading the run was better and cheaper here. With 7 failures the smaller differences may be
  chance.
- When ours was sure it was right, 3 of 3. In the other 4 it said it was not settled; its likeliest turn was right in one.
- It fails where the model tends to make the same mistake again, or seldom succeeds from any point. Such tasks are common
  among runs that fail by themselves, unlike among planted mistakes. Without a corrected answer a replay cannot see them.
- Next to the other replaying method it found one more, with about a quarter of the steps.
- In these tasks every step can be worked out again from the record, which suits a reader. Where that is not possible, reading
  is much weaker (about 40% on TraceElephant and Who&When). This test does not cover that case.
- Two readers sometimes gave no answer because their thinking passed the limit of 2,500 tokens. The long-thought reader had
  9,000.
- The search was changed once after the runs were collected and before any was compared: a turn is named only when a replay
  from before it succeeded and one from after it did not.
