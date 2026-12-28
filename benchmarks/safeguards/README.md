# What is lost when a safeguard is switched off?

One scripted run writes ten files, one of them twice, and runs five commands that write files
themselves. It is repeated with every safeguard on, with each one off in turn, and with none. No model
is called and no safeguard here calls one, so the extra model cost is zero.

    python -m benchmarks.safeguards.measure faults
    python -m benchmarks.safeguards.measure cost [--files 200] [--reps 15] [--only all "no command_effects"]

## Faults and cost, 27 December 2026

Nine faults are planted, one at a time. With everything on, all nine are found or stopped. With nothing
on, none is. Time is what a model turn takes less when the safeguard is off (16 turns, 200 files, median of
15 runs on one Windows laptop). A run takes 1,805 ms with everything on and 863 ms with nothing on.

| Switched off | Faults then missed | Time saved per turn | Storage saved |
| --- | --- | --- | --- |
| Signed checkpoint outside the run (`anchor`) | history rewritten and resealed; end of the history deleted | within noise | 2 KB |
| Record of model turns (`model_turns`) | stored model answer edited; source of a wrong value | 14 ms | 180 KB |
| Calls written ahead (`write_ahead`) | none | within noise | 64 KB |
| Heartbeat (`heartbeat`) | when a process died while waiting | within noise | 4 KB |
| Versions of written files (`file_versions`) | none | within noise | 0 KB |
| Files that commands change (`command_effects`) | a file a command left behind | 27 ms | 62 KB |
| Rule on who may approve (`approval_rule`) | a write approved by a model | within noise | 16 KB |
| All of them | all nine | 59 ms | 349 KB |

Differences below about 8 ms a turn are within the noise: some settings with a safeguard off came out
slower than with everything on.

- **Watching the files that commands change costs most, and its cost grows with the project.** With 2,000
  files it takes 144 ms a turn, since every call compares the whole tree before and after.
- **Two safeguards are covered by others here.** A call written ahead is also named by the last recorded
  model turn, though that does not show that the call began. A file the agent wrote is also caught by
  watching the tree, unless the tree is too large to watch.
- 59 ms is about 1 to 3% of a model turn of 2 to 5 seconds. That turn time is an assumption, not a
  measurement.

Limits: one planted case per fault, so this shows which safeguard answers which question and not a rate of
detection. The faults were chosen to match the safeguards. Checks that call a model are measured in
[`benchmarks/containment`](../containment/README.md).
