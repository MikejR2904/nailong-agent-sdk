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

# Reading and replaying together

`together.py`, `prove_blame` in the SDK. The reader with long thought names the turn and writes what it should have found.
The run is replayed from that turn in pairs, with the turn put right and with it left as it was. The blame is proven when
success is clearly more likely with it put right (Fisher's exact test, at most a 2% chance, looked at after 4, 8 and 12
pairs) and rejected when it changes nothing. A rejected blame goes back to the reader, at most twice.

## Written down before the run, 28 December 2026

- All 10 failed runs of seed 7, 7 of which were already used to compare the methods. This is a second look at those 7, not a
  new sample. New spending stops at 0.25 dollars.
- Counted: the right turn by the reader alone (its first answer) and by both together; how many causes are proven, and how
  many of those are right.
- In every run one wrong turn, drawn by chance before or after the origin, is also blamed on purpose. The reader does that
  step again. Counted: how many of these are proven, which would be a mistake.
- The reader alone named 7 of 7 before, so both together can hardly name more. What replaying can add is proof.

## Added after the first result, and written down before it was run

In all ten runs the wrong blame was rejected without a replay, because the reader did the step again and found nothing to
correct. That is a weak test, so two harder blames are made in each run, inside the same limit:

- a later turn (15) with a wrong correction. The replays should reject it.
- the turn that sizes the buffers for the spoilt path, given the figure it would have had without the mistake. It could not
  have known this from what it was shown. We expect the replays to be fooled, because the figure does save the run.
- A guard is tried against the second: the reader does only that step again, seeing just what the turn was shown. A correction
  it does not arrive at is one the turn could not have known.

## Result, 28 December 2026

`together_results.json`. New spending: 0.175 dollars.

| Over 10 failures | reader alone | reader and replay |
| --- | --- | --- |
| Names the right turn | 10 | 10 |
| Causes proven by experiment | none, it cannot | **10, all right** |
| Dollars per failure | 0.002 | 0.016 |

| Wrong blames | falsely proven, without the guard | with the guard |
| --- | --- | --- |
| A wrong turn, redone by the reader | 0 of 10 | not needed |
| A later turn, corrected wrongly | 0 of 10 | not needed |
| A turn that passed the mistake on, told the right figure | **8 of 10** | 0 of 10 |

- Together they do not find more than the reader alone, which made no mistake here. They add proof. With the correction in
  hand the replays also settle the mistakes the model makes again and again, where the search alone found 4 of 7.
- The second kind of wrong blame fools the replays, as expected. The guard stops all of them. With one redo it also refused 4
  of the 10 true causes, because the model often slips on the long sum. With three redos, any of which may agree, it refuses
  1 of 10. So with the guard 9 causes are proven, 1 is left open and none is wrong.
- The guard's number of redos was chosen on these same runs. Ten runs are few: 10 of 10 is compatible with a true rate of
  about 72%. The tasks suit a reader, and seven of the runs had been used before.

# The whole method on fresh, harder failures

`method.py`: read, redo, replay, and ask again when a blame falls. The tasks have 34 steps instead of 18 (`7x8` style names: eight
paths).

## Written down before the test runs were made, 28 December 2026

- Practice: 6 runs of `11x8`, of which 2 failed. They showed that the guard of `together.py` throws out a right blame when the
  model repeats its own mistake each time it redoes the step. Now, when redoing gives nothing new, the model is asked three times
  which of the two findings follows from what the turn was shown, and the blame falls unless the reader's wins twice. On the ten
  old failures, the ten old tricks and the two practice failures it kept 11 of 12 right blames and stopped 10 of 10 tricks.
- Test: 24 new tasks, `12x8`. At most the first 8 failures. All spending on this part, practice included, stops at 0.50 dollars.
- **Stop early:** the reader is asked first. If its first answer is right in every failure, there is nothing for the method to
  win, and only what is needed to show the proofs is spent.
- Counted: the right turn by the method, by the reader alone (its first answer), by *reading three times* and by *turn by turn*
  (the best published way before). *By halves* and *reading once* are left out to save money; they were weaker before.
- Also counted: proven causes and how many are right, and blames that fell although they were right.
- `method.py` is not changed after this point.

## Result, 28 December 2026

`method_results.json`. 13 of the 24 runs failed; the first 8 count. The reader's first answer was right in all 8, so the
comparison with the other readers was stopped as written down, and only the proofs were made. Spent: 0.476 dollars.

| Over 8 fresh failures | reader alone | the method |
| --- | --- | --- |
| Names the right turn | 8 | 8 |
| Causes proven | none, it cannot | 7, all right |
| Left open | | 1 (right, but only 3 of 12 replays succeeded with the turn put right) |

- **No gain in finding the turn.** 34 steps did not make the reader err, so these tasks cannot show one.
- The proofs hold on fresh runs with nothing changed: with the ten before, 17 of 18, on two sizes of the same kind of task.
- In 3 of the 8 the model repeated its own mistake when it redid the step. The older guard would have thrown out or left open
  these right blames; asking which of the two findings follows kept all three.

## Two mistakes in one run, 28 December 2026

`two_faults.py`, `two_faults_results.json`. No real model and no cost. Scripted agents do 32 sizing tasks of 10 steps with planted
mistakes, and a scripted reader names two of the turns. So this tests what is done with the names, not how well a model finds
them. The cases were written together with the code, not beforehand: they show that it does what it is meant to, not how often
real failures look like this.

`settle_faults` puts one mistake right while the others stand, and puts them right together when none alone saves the run. *One at
a time* is the test as it was: the first named turn that saves the run is blamed, with every later turn done again.

| Runs with exactly the needed turns named | runs | one at a time | `settle_faults` |
| --- | --- | --- | --- |
| Two mistakes that each spoil the plan | 8 | 0 | 7 |
| One such mistake and a harmless slip | 8 | 7 | 7 |
| One mistake and its repetition | 8 | 8 | 8 |
| The same, named as two mistakes of their own | 8 | 8 | 8 |
| All | 32 | 23 | 30 |

- **Why one at a time fails on two mistakes:** the replay does the later turns again and makes the second mistake no more. In 7 of
  the 8 it blamed only the first one and called that proven.
- The two misses of `settle_faults` are "not proven", not a wrong name. Both are the same task with a model that gets each step
  wrong 3 times in 100, where chance spoilt too many replays.
- In the nailong app `/causes ERROR` does this on a refused `/plan` task and drafts a lesson; `tests/test_causes.py` there runs the
  whole way with scripted agents, up to trying the lesson on the failure it came from.
- Not known yet: how often a real model names the right two or three turns, and whether a lesson helps on another task.

## A design task: Tensor-V, 29 December 2026

`tensor_v.py`, `tensor_v_results.json`. No real model and no cost. A scripted agent settles a small matrix unit in 10 steps. A
model of the unit then executes the plan, so a mistake shows only at the end, as a wrong product, stale data or wrong cycles.
The planted mistakes come from reading a real proposal: twice the true peak, only read-after-write checked, no cache step.
The reader is scripted and names the planted turns, so this again tests what is done with the names. Five runs of each kind: one
without other slips, four in which the agent also gets a step wrong 2 times in 100.

| Planted | runs | exactly the needed turns blamed | each blamed turn alone |
| --- | --- | --- | --- |
| One mistake | 5 | 5 | enough |
| One mistake and a harmless one | 5 | 5 | enough; the harmless one is rejected |
| One mistake that a later turn repeats | 5 | 5 | enough; the later turn is recognised as a repetition |
| Two mistakes | 5 | 5 | not enough, only both |
| Three mistakes, guard on | 5 | 3 | not enough; 2 runs left as "not proven" |
| Three mistakes, compared in pairs without the guard | 5 | 5 | not enough, only all three |

- **The guard refuses some runs with many mistakes.** It asks whether the model repeats its recorded turns. A planted mistake is a
  turn the model does not repeat, so three of them make a faithful model look unfaithful. The runs in pairs were added after this
  was seen. The nailong app already works in pairs.
- No wrong turn was blamed in any of the 30 runs.
- Not shown: that a real model names the right turns on a design task, or that real design failures look like these.
