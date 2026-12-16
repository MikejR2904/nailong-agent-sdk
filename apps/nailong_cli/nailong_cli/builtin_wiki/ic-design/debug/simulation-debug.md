# Simulation debug method: reproduce, minimize, localize, root-cause, fix, prove

A failing simulation is a symptom at the output of a long causal chain. Debug by working
backward from the first wrong value, with a method, not by guessing.

## 1. Reproduce deterministically

- Record: test name, seed, command line, tool version, RTL hash, plusargs. Re-run with the same
  seed and confirm the same failure at the same time. If it does not reproduce, suspect an
  uninitialized value, a race, or a time-zero ordering issue (see below).
- Re-run with waveform dumping on only for the failing seed. Dump the needed scopes, not
  everything.

## 2. Minimize

- Shorten the test: stop at the first failure (UVM max quit count 1, `$fatal`).
- Remove unrelated stimulus; reduce to the smallest sequence that fails.
- Reduce configuration: smaller parameters, one agent, one instance.

## 3. Find the first wrong value

- The failure message is the last effect. Find the earliest time any signal deviates from what
  the specification says: the first mismatching transaction, the first X, the first assertion
  firing, the first protocol violation.
- Walk backward from the mismatch: which register or output has the wrong value? Which inputs or
  state feed it? Trace drivers (Verdi "trace drivers" / SimVision "Trace Driver"): for each
  contributing signal at that time, check whether it is correct. Stop at the first point where all
  inputs are right and the output is wrong (RTL bug) or where an input is wrong (go upstream).
- Check across clock edges: a value at cycle N came from cycle N-1 registers; use the waveform
  at the preceding edge.

## 4. Classify the bug

| Class | Typical sign | Where to look |
|---|---|---|
| RTL logic bug | wrong value with right inputs | the logic expression, case ordering, width, sign |
| Spec misunderstanding | RTL does what code says, spec says otherwise | the specification text; ask |
| Testbench bug | stimulus illegal, checker wrong, model wrong | the driver, monitor, scoreboard, constraints |
| Race / ordering | passes with a different seed or simulator | blocking vs nonblocking, clock generation, time-zero |
| X / initialization | X at the point of failure | reset, uninitialized reg, multi-driver, unconnected port |
| Clock/reset | wrong edge, glitch, reset not released | clock generation, reset sequence |
| Timing-related (GLS) | only with SDF or only at gates | [[verification/gate-level-simulation]] |
| Tool/simulator issue | works in another simulator or with different flags | last resort; produce a minimal repro |

## 5. Tracing X

1. Find the earliest X on the cone of the failing output.
2. Walk back to where the X originates: an uninitialized `reg`, a flop before reset, a signal
   driven by an unconnected port, a conflicting driver, an out-of-range index, a `case` with no
   match, a division by zero, a `x` literal.
3. Check the testbench: every input driven? reset applied long enough and with clocks running?
4. A flop reset by an asynchronous reset needs the reset to assert once: some flops are only
   reset by a synchronous reset that needs a clock.

## 6. Races

- Symptoms: result differs by simulator, by seed, by compile option, or when `#0` or assignment
  order changes.
- Causes: blocking assignments in clocked blocks; the testbench driving signals on the clock edge
  with blocking assignments; clock derived from a data signal with delta delay; multiple drivers
  in procedural code; `always @(posedge clk)` reading signals the testbench updates at the same
  edge.
- Fix with nonblocking assignments in sequential code, clocking blocks in the testbench, driving
  testbench stimuli with a small offset after the edge, and a single clock source.

## 7. Hangs and deadlocks

- Simulation stalls with simulated time not advancing: a zero-delay loop (combinational loop or
  a `forever` with no delay). Use the simulator's loop detection or interrupt and inspect the
  stack (`ucli` / `Ctrl-C` then `where` in VCS, `stop`/`where` in Xcelium).
- Simulated time advances but nothing happens: a testbench thread waits for an event that never
  comes (missing response, objection never dropped, `wait` on a signal that stays X).
- Add a watchdog and print what each process waits for.

## 8. Fix and prove

- Fix the cause, not the checker. If the checker was wrong, fix it and note why (with the spec
  reference).
- Re-run the failing seed; then a batch of new seeds and the full relevant regression subset.
- Add a regression test or assertion that would have caught this bug earlier (a directed test,
  an assertion at the module boundary). A bug without a new check will come back.
- Record the root cause class in the bug report.

## Waveform technique

- Add signals by hierarchy, use radix/enums, group by function, bookmark the failure and the first
  deviation.
- Use markers and differences between two runs: compare a passing and failing seed with the
  waveform compare tool (Verdi, SimCompare) to find the first divergence.
- Use annotation of values in source code view and the schematic trace to see the structure.
- Save the signal set so you can reload it for the next run.

## Related pages

[[synopsys/verdi-guide]], [[cadence/xcelium-guide]], [[synopsys/vcs-guide]], [[verification/testbench-coding]],
[[verification/uvm-guide]], [[flow/agent-playbook]].
