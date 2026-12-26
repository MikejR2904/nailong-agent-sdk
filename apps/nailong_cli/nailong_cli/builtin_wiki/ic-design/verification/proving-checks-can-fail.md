# Prove that a check can fail: negative controls, planted bugs and mutation

Use before you report "all tests pass", "proven" or "clean", and whenever the same person or agent
wrote both the design and its test. Tags are explained in [[start-here]].

## Why

A passing check gives evidence only if it would have failed on a broken design. A testbench that
passes says little when nobody knows what it tests [S:mcydocs]. The risk is higher with an agent that
writes RTL and test from the same misreading of the specification: both agree and both are wrong.

Published numbers show the gap:

- A study of a cryptographic accelerator accepted a check only if it killed every fault its agents had
  written. Measured on three modules, the simulation checks then killed 303 of 399 faults chosen by a
  tool, or 80 to 93 percent of those that change behaviour [S:park2026fips]. Faults you invent are
  easier than faults you did not think of.
- In a benchmark of RTL written by models, 29.6 percent of the more complex designs that passed
  simulation were still judged to need more verification evidence [S:zhang2026veriscope]. That
  judgement came from a model-based review, so treat the number as an indication.

## The minimum: one negative control per claim

For every claim ("the FIFO never overflows"), name one change to the design that makes it false.
Apply it to a COPY, run the same check with the same command, and see it fail for the right reason.
Then run the original again.

| Check | Planted fault that must be caught |
|---|---|
| Scoreboard | flip one output bit; drop one beat; swap two beats |
| Handshake assertion | change data while stalled |
| FIFO test | full flag one entry late |
| Pipeline test | remove one forwarding path; remove the flush |
| FSM test | one wrong next state; one unreachable exit |
| Signed arithmetic | drop one `$signed`; accumulator one bit narrower |
| Reset test | remove the reset of one control flop |
| Formal proof | weaken the logic behind the property; or assert the opposite |
| Equivalence check | change one gate in a copy of the netlist |
| Timing report | cut the period to a tenth: violations must appear |
| Lint, CDC | remove one synchronizer in a copy |
| DRC, LVS | add a short; delete one wire |

If the check still passes, it is broken: wrong file, disabled assertion, compare never reached,
black-boxed module, path without constraint. Fix the check first and do not report the pass.

## Signs of an empty pass

- Zero compared items. Make the testbench print the number of comparisons and fail if it is zero.
- Assertion never triggered. For `a |-> b` also cover `a`.
- A formal proof that finishes at once. Check for contradictory assumptions with a cover of a normal
  transaction. If that cover is unreachable, the proof is worthless.
- A bounded proof shallower than the behaviour. A FIFO of depth 64 needs more than 64 cycles before
  it can be full.
- Equivalence with unmatched points or black boxes that nobody explained.
- Timing with unconstrained endpoints: `check_timing` lists them.

## Mutation testing

A tool makes many small changes to the netlist, one at a time, and runs the test on each. MCY uses
Yosys to make them and formal methods to remove the changes that do not affect the outputs
[S:mcydocs]. The Yosys command is `mutate` [S:mcydocs].

- Killed: the test failed on the mutant. Good.
- Survived: the test missed it. Either the change makes no difference (equivalent) or the test has a
  gap. Look at survivors: each real one names a missing test.
- Kill rate = killed / (all - equivalent). Report the number of undecided mutants too.
- Draw a fresh set after improving the tests. A rate measured on the set used for tuning is too high.
  In the study above, tests written from survivors raised one module's rate on a fresh draw from 48
  to 74 percent [S:park2026fips].
- Single-bit mutants do not imitate missing logic [S:park2026fips]. Missing features are found by
  going through the specification, not by mutation.

Without a mutation tool: write 10 faults by hand in different parts of the block (compare, enable,
reset, width, sign, index, priority, off by one, stall, last item), and keep the list with the test.

## Independent expected values

- Take expected values from the specification, a reference model by someone else, or published test
  vectors. Never copy them from the simulation of the design under test.
- If one agent writes the RTL, let another write the test from the specification only, without
  seeing the RTL.
- Do not change the test and the design in the same step.

## What to write in the report

For each claim: the check, the command, the number of items compared or the proof depth, the planted
fault and the failure it produced, then the pass on the real design. Example:

```
Claim: no beat is lost under backpressure
Check: scoreboard, 200 seeds, 1,024,000 beats compared, 0 mismatches
Control: removed the skid register in a copy, seed 3 fails at beat 17
Not covered: reset during a stall
```

## Related pages

[[verification/strategy]], [[verification/formal-verification]], [[verification/coverage-closure]],
[[verification/assertions-sva]], [[flow/agent-playbook]], [[flow/checklists]].
