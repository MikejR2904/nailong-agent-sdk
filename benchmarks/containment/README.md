# Planted errors: how far one wrong result goes in a team

`planted_errors.py` plants one wrong result in a random plan of ten tasks, run three at a time, and
counts how far it goes with and without task checks. Workers and checks are scripted, no model is
called, and a worker always copies a wrong input into its own result, which is the worst case.

```
python -m benchmarks.containment.planted_errors --plans 500
```

Averages for each plan, 500 plans in each row, on 2026-12-27. The plans are the same in every row;
the order parallel tasks finish in is not fixed, so a second run differs a little.

| Check | Wrong results at the end | Wrong and not flagged | Irreversible calls made on wrong work | Error caught | Task runs started before it was caught | Right results rejected | Task runs (10 is the least) | Plans fully right | Late redos that began at the source |
|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| none | 4.83 | 4.83 | 4.83 | 0% | - | 0.00 | 10.0 | 0% | - |
| catches 100% | 0.00 | 0.00 | 1.00 | 100% | 0.00 | 0.00 | 11.0 | 100% | - |
| catches 80% | 0.03 | 0.03 | 1.22 | 97% | 0.47 | 0.00 | 11.3 | 97% | 100% |
| catches 50% | 0.24 | 0.24 | 1.75 | 86% | 1.41 | 0.00 | 11.7 | 86% | 100% |
| catches 50%, and misses the same mistake every time | 2.32 | 2.32 | 2.83 | 51% | 0.00 | 0.00 | 10.5 | 51% | - |
| catches 50%, blames the nearest task instead of the source | 0.28 | 0.28 | 1.90 | 87% | 1.42 | 0.00 | 11.8 | 85% | 76% |
| catches 50%, blames nearest, quotes the wrong text | 0.28 | 0.28 | 2.05 | 87% | 1.40 | 0.00 | 11.9 | 84% | 81% |
| catches 50%, blames nearest, quotes it half the time | 0.29 | 0.29 | 1.99 | 87% | 1.36 | 0.00 | 11.9 | 85% | 80% |
| catches 80%, blames nearest | 0.03 | 0.03 | 1.22 | 97% | 0.48 | 0.00 | 11.3 | 97% | 96% |
| catches 80%, blames nearest, quotes the wrong text | 0.03 | 0.03 | 1.26 | 97% | 0.49 | 0.00 | 11.3 | 97% | 99% |
| catches 80%, 5% false alarms, blames nearest, quotes the wrong text | 0.04 | 0.04 | 1.28 | 97% | 0.51 | 0.46 | 11.6 | 91% | 99% |
| catches 50%, says "unknown" for the rest | 0.22 | 0.00 | 1.00 | 87% | 1.41 | 0.00 | 11.7 | 87% | 100% |
| catches 80%, rejects 5% of right results | 0.03 | 0.03 | 1.22 | 97% | 0.49 | 0.48 | 11.5 | 92% | 100% |

When a result was withdrawn late, 53% to 61% of the tasks already started were left alone.

**Starting a redo earlier.** "Quotes the wrong text" means the check copies the wrong words, so the runner
can look for the earliest task that already gave them and ask the check about that task too. With 6,000
plans for each of the two settings (catches 50%, blames the nearest task), late redos began at the source
84% of the time with quotes and 73% without. The outcome did not improve: 85.0% of the plans ended
fully right with quotes and 86.3% without, for about 0.1 more task runs. Here a redo from the wrong
place gives the check one more independent chance to notice, which a real check that keeps missing the
same mistake would not get. So this measures where a redo starts, not that results get better.

**Checking only some tasks.** A check costs money, so the app asks its reviewer about some results only.
300 plans for each cell; "plans fully right / checks for each plan":

| Tasks that are checked | catches 80% | catches 50% | catches 50%, misses the same mistake every time |
|---|---:|---:|---:|
| every task | 97% / 11.2 | 85% / 11.4 | 52% / 10.5 |
| those that 2 or more tasks build on | 58% / 4.0 | 41% / 3.9 | 31% / 3.7 |
| as many tasks, picked at random | 74% / 4.3 | 59% / 4.2 | 41% / 3.8 |
| those that nobody builds on | 90% / 5.1 | 73% / 5.1 | 51% / 4.6 |
| those that 2 or more build on, and those that nobody does | 95% / 8.6 | 80% / 8.8 | 53% / 8.0 |

Checking only what many tasks build on is worse than picking at random, because a mistake that starts
anywhere else is never looked at. It does stop mistakes early: 1.8 irreversible calls on wrong work with
a check that catches 80%, against 2.5 at random and 3.1 when only the last tasks are checked. So the app
checks both kinds. Here a wrong input is always copied, which makes the last tasks a good place to look;
when a later task hides a mistake instead of repeating it, they are a worse one.

What this shows is what the runner does with a check of a given quality. It does not show how good a
real check is. In most rows a check gets a new, independent chance at every task the error reaches,
which flatters a weak one. A real check that misses a mistake once is likely to miss it again, and the
row "misses the same mistake every time" shows that case: later checks then add nothing. The one
irreversible call that remains even with a perfect check is the wrong task's own, made before its
answer is checked.
