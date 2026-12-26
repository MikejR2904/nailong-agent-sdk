# Functional verification strategy: plan, layers, methods, regression and sign-off

Verification answers one question: does the RTL do what the specification says, in every
situation that matters? It is planned, measured and closed with evidence, not "run tests until
nothing fails".

## 1. Verification plan

Write it before the testbench. For each feature in the specification list:

- the feature and its source (spec section),
- how it is verified: directed test, constrained-random scenario, assertion, formal property,
  emulation or system test,
- the coverage item that proves it was exercised (functional coverage point, cross, assertion
  cover),
- the owner and the closure criterion.

Include: reset and clock behaviour, register map (reset values, access types, side effects),
all interfaces and protocols, error and corner cases (full/empty, back-pressure, overflow, illegal
commands, abort), power states, low-power sequences, configuration cross products, performance
or latency requirements, and interrupt behaviour.

## 2. Layers

| Layer | Method | Catches |
|---|---|---|
| Unit/block | self-checking testbench, assertions, formal | logic bugs close to the source, fast debug |
| Subsystem | constrained-random, UVM, protocol VIPs | integration, protocol, ordering |
| Chip | directed system tests, firmware, emulation | software/hardware interaction, performance |
| Gate level | selected simulation of netlist | reset/X/timing-check problems, see [[verification/gate-level-simulation]] |
| Formal | property checking, equivalence | exhaustive proof of local properties, no-bug assurance |

Verify at the lowest layer that can see the bug; it is the cheapest place to debug.

## 3. Testbench architecture (see [[verification/testbench-coding]] and [[verification/uvm-guide]])

Generator/stimulus, driver, monitor, scoreboard or reference model, coverage collector, and
checkers (assertions). The scoreboard compares the DUT with an independent model derived from the
specification, not from the RTL. A model copied from the RTL shares its bugs.

## 4. Directed vs constrained-random

- Directed tests: for bring-up, reset, register access, and rare corner cases that random cannot
  reach quickly.
- Constrained-random: random sequences with constraints that keep stimulus legal and biased toward
  interesting cases. Run many seeds; log the seed; every failure must reproduce from its seed.
- Always add a way to reach corner cases deliberately (weights, directed sequences) once coverage
  shows random is missing them.

## 5. Checking

- Self-checking: pass/fail decided by the testbench, not by reading waveforms.
- Every test must be able to fail: inject a bug (mutation) occasionally to prove the environment
  detects it. A scoreboard that never saw a mismatch is untested.
- Timeouts: every wait has a bound; a hang is a failure with a message.
- Protocol assertions at interfaces: [[verification/assertions-sva]].
- Final-phase checks: no outstanding transactions, queues empty, no unexpected `UVM_ERROR`.

## 6. Coverage and closure (see [[verification/coverage-closure]])

Closure means: planned features are covered, code coverage holes are explained or excluded with
reason, the regression passes with zero unexplained failures, and open bugs are triaged. Track
bug rate: a flat bug-discovery curve with high coverage is the closure signal; a rising curve is
not closed even at 100 percent coverage.

## 7. Regression management

- Run the full regression nightly with random seeds; run a smoke test on every commit.
- Keep results reproducible: tool version, seed, test name, command line, RTL git hash.
- Triage failures by signature (first error message, assertion name) and de-duplicate; assign.
- Never "fix" a failing test by weakening the check without a spec reason.
- Re-run the failing seed after a fix, then a batch of new seeds.

## 8. Methods beyond simulation

- Formal property checking proves assertions for all inputs within bounds: control logic, arbiters,
  FIFOs, protocol, deadlock freedom. See [[verification/formal-verification]].
- Equivalence checking proves two representations the same: RTL vs netlist, or RTL vs RTL after a
  change. See [[synthesis/netlist-verification]].
- Emulation/FPGA prototyping runs long software scenarios; plan the debug visibility.

## 9. Sign-off criteria example

- 100 percent of the plan's cover items hit or waived with reason.
- Code coverage (line, branch, condition, FSM, toggle as relevant) at target with explained holes.
- All assertions: no failures; cover properties hit; formal proofs complete or bounded with agreed
  depth.
- Regression: zero failures across N consecutive nightly runs with fresh seeds.
- All open bugs triaged; none critical or high.
- Gate-level and equivalence checks pass on the release netlist.

## Related pages

[[verification/proving-checks-can-fail]], [[verification/testbench-coding]], [[verification/uvm-guide]], [[verification/assertions-sva]],
[[verification/coverage-closure]], [[verification/formal-verification]], [[debug/simulation-debug]].
