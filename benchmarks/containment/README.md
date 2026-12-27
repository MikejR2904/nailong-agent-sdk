# Planted errors: how far one wrong result goes in a team

`planted_errors.py` plants one wrong result in a random plan of ten tasks, run three at a time, and
counts how far it goes with and without task checks. Workers and checks are scripted, no model is
called, and a worker always copies a wrong input into its own result, which is the worst case.

```
python -m benchmarks.containment.planted_errors --plans 500
```

Averages for each plan, 500 plans in each row, on 2026-12-26. The plans are the same in every row;
the order parallel tasks finish in is not fixed, so a second run differs a little.

| Check | Wrong results at the end | Wrong and not flagged | Irreversible calls made on wrong work | Error caught | Task runs started before it was caught | Right results rejected | Task runs (10 is the least) | Plans fully right |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| none | 4.83 | 4.83 | 4.83 | 0% | - | 0.00 | 10.0 | 0% |
| catches 100% | 0.00 | 0.00 | 1.00 | 100% | 0.00 | 0.00 | 11.0 | 100% |
| catches 80% | 0.04 | 0.04 | 1.23 | 96% | 0.50 | 0.00 | 11.3 | 96% |
| catches 50% | 0.25 | 0.25 | 1.73 | 86% | 1.37 | 0.00 | 11.7 | 86% |
| catches 50%, and misses the same mistake every time | 2.33 | 2.33 | 2.83 | 50% | 0.00 | 0.00 | 10.5 | 50% |
| catches 50%, blames the nearest task instead of the source | 0.32 | 0.32 | 2.00 | 86% | 1.41 | 0.00 | 11.8 | 84% |
| catches 50%, says "unknown" for the rest | 0.24 | 0.00 | 1.00 | 86% | 1.38 | 0.00 | 11.7 | 86% |
| catches 80%, rejects 5% of right results | 0.04 | 0.04 | 1.22 | 97% | 0.49 | 0.47 | 11.5 | 91% |

When a result was withdrawn late, 53% to 60% of the tasks already started were left alone.

What this shows is what the runner does with a check of a given quality. It does not show how good a
real check is. In most rows a check gets a new, independent chance at every task the error reaches,
which flatters a weak one. A real check that misses a mistake once is likely to miss it again, and the
row "misses the same mistake every time" shows that case: later checks then add nothing. The one
irreversible call that remains even with a perfect check is the wrong task's own, made before its
answer is checked.
