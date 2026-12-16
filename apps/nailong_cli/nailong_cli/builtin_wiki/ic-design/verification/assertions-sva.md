# SystemVerilog Assertions (SVA): patterns, pitfalls and use in simulation and formal

Assertions turn specification rules into executable checks. Concurrent assertions are sampled at a
clock, immediate assertions are evaluated when executed. The same properties run in simulation, in
formal tools and in emulation.

## Core forms

```systemverilog
// immediate (procedural, checked when executed)
always_comb assert (!(rd_en && wr_en)) else $error("simultaneous rd/wr");

// concurrent: every request is acknowledged within 1 to 4 cycles
property p_req_ack;
  @(posedge clk) disable iff (!rst_n)
  req |-> ##[1:4] ack;
endproperty
a_req_ack: assert property (p_req_ack) else $error("req not acked in 4 cycles");
c_req_ack: cover  property (p_req_ack);
```

- `|->` overlapped implication: the consequent starts in the same cycle as the antecedent match;
  `|=>` non-overlapped: next cycle. `##N` delay, `##[m:n]` range, `[*n]` repeat, `[->n]` goto,
  `$rose/$fell/$stable/$past`, `throughout`, `within`, `first_match`, `intersect`.
- `disable iff (!rst_n)` stops evaluation during reset; without it assertions fail during reset.
- Use `assume property` for input constraints in formal (and in simulation they act as checks);
  `cover property` to prove an interesting scenario is reachable.

## Pitfalls

- Vacuous pass: `req |-> ##1 ack` passes when `req` never occurs. Always add a `cover property`
  on the antecedent, and review the cover hit count. A property that was never exercised proves
  nothing.
- Sampling: concurrent assertion values come from the preponed region (before the clock edge
  updates). A signal that changes at the edge is seen with its OLD value. Match this when writing
  `$past` and `|=>` expectations.
- Unbounded eventualities (`s_eventually`, `##[1:$]`) never fail in simulation; they only report at
  the end or never. Use bounded ranges for checks in simulation; unbounded ones are meant for
  formal liveness.
- Multiple clocks: each property uses one clock; clock-crossing needs explicit clock for each
  sub-sequence, or avoid.
- Local variables in sequences capture data across cycles for scoreboard-like checks.
- Overuse of `$past` in large expressions slows simulation.
- Assertions on gated or derived clocks fire unpredictably; use the main clock with enables.
- X values: a comparison with X is X, which `assert` treats as false for the consequent; check
  for X explicitly (`!$isunknown(sig)`) where it matters.

## Where to put them

- Interface protocol assertions in the interface or a bound checker module (`bind`) so RTL files
  stay unchanged; the same checker is reused at block and chip level.
- Assertions on internal invariants (one-hot state, FIFO not overflowing, counter bounds, no
  multi-driver) in the RTL itself, under `ifndef SYNTHESIS` or `synopsys translate_off` guards,
  or via bind.
- Assumptions only for formal at the boundaries; do not leave assumption into the chip simulation
  as check disabled.

## Formal-friendly assertions

- Keep properties small, bounded and on state, not on long sequences.
- Add assumptions for the environment as properties on inputs, not by editing RTL.
- Prove the assumption is not contradictory with a cover property (an over-constrained formal
  environment proves everything vacuously).
- See [[verification/formal-verification]] for convergence techniques.

## Common SVA mistakes

| Mistake | Effect |
|---|---|
| no `disable iff` | failures during reset |
| `|->` where `|=>` was meant | off-by-one-cycle checks |
| `req ##1 ack` without implication | requires req every cycle, fails otherwise |
| checking an output the same cycle the input changes | racing with sampled values |
| `assert` without `cover` for antecedents | vacuous passes hidden |
| using `$stable` on the first cycle | `$past` is X/previous reset value |
| unbounded `##[1:$]` for a simulation check | never fails |

## Debugging a failing assertion

1. Read the failure message: assertion name, time, and the attempt start time.
2. Open the waveform at the attempt start, not only at the failure time (the failure is at the end
   of the sequence). Most tools offer an assertion debug view (Verdi `nAssert`, Indago/SimVision
   assertion browser).
3. Evaluate each sub-expression at each cycle of the attempt, with sampling in mind.
4. Decide: RTL bug, wrong assertion, or wrong assumption about sampling or reset.

## Related pages

[[verification/formal-verification]], [[verification/strategy]], [[debug/simulation-debug]],
[[cadence/jaspergold-guide]], [[synopsys/verdi-guide]].
