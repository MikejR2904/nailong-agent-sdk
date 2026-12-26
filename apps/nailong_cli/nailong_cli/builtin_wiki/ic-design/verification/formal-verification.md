# Formal verification: property checking, equivalence, constraints and convergence

Formal methods check all input sequences within limits instead of sampled ones. Use them where
simulation is weak: control-heavy logic, arbiters, FIFOs, protocol compliance, deadlock, reset
behaviour, and equivalence after a change.

## Kinds

| Kind | Question | Tools |
|---|---|---|
| Property checking (model checking) | does the assertion hold for all inputs? | JasperGold, VC Formal |
| Equivalence checking (combinational) | do RTL and netlist compute the same function at every compare point? | Formality, Conformal |
| Sequential equivalence | are two designs with different state encoding or timing equivalent? | JasperGold SEC, VC Formal SEQ |
| Formal apps | connectivity, register checks, X-propagation, CDC, deadlock | JasperGold apps, VC Formal apps |

Equivalence of RTL and gates is in [[synthesis/netlist-verification]]. This page covers property
checking.

## Property checking flow

1. Compile the RTL; set clocks and resets (`clock`, `reset` commands in Jasper; in VC Formal via
   setup). A wrong reset or clock is the commonest cause of nonsense results.
2. Write or reuse assertions (see [[verification/assertions-sva]]) and cover properties.
3. Add assumptions on inputs that describe legal environment behaviour. Every assumption is a
   possible hole.
4. Prove. Results per property: **proven** (holds for all inputs, unbounded), **bounded proven**
   (holds up to N cycles), **falsified** (counterexample trace), **undetermined** (ran out of
   resource).
5. Analyze counterexamples: a trace is either a real bug or a missing assumption.
6. Check the environment is sane: cover properties on the interesting scenarios must be reachable
   (a "covered" result with a trace); unreachable covers mean over-constraint.

## Results to distrust

- Everything "proven" quickly in a new environment: check that cover properties are reachable and
  that assumptions are not contradictory. An over-constrained environment proves anything.
- Bounded proofs presented as complete.
- A proof of an assertion that is vacuous because the antecedent is unreachable (cover the
  antecedent).

## Convergence techniques when proofs are undetermined

- Reduce the cone of influence: black-box large irrelevant blocks, cut datapath, remove unrelated
  logic with `abstract` / `blackbox` commands.
- Abstractions: replace memories with small abstract models (a few addresses, symbolic data),
  counters with smaller widths, wide data with a few symbolic bits.
- Case-splitting and helper assertions: break a property into smaller lemmas; prove invariants
  first and assume them for the target property (assume-guarantee).
- Induction depth and engine selection: let the tool try different engines; set a longer time on
  the hard properties; seed variation.
- Constraints by parameterization: shrink parameters (FIFO depth 4, data width 8) for the proof
  and rely on parametric reasoning for scale.
- Cut points on signals that are not interesting to the property.
- Use covers to check reachability of deep states; if a state cannot be reached in the bound the
  property may be untested.

## Good formal targets

- Arbiter fairness and no starvation (bounded liveness), mutual exclusion.
- FIFO: no overflow/underflow, data order, flags correct.
- Protocol compliance (valid/ready stability, request/response matching).
- FSM: no deadlock state, reachability, legal transitions.
- Register interface: reset values, write/read properties.
- Connectivity between blocks from a spreadsheet (formal connectivity app).
- X-propagation and reset checks (X-prop app).

## Poor formal targets

Large arithmetic datapaths (multipliers), long data-dependent pipelines, algorithmic correctness
with large state, software-driven scenarios.

## Combining with simulation

- Use formal-proven assertions in simulation as checkers; use formal results to exclude coverage
  holes (unreachable).
- Re-run formal on RTL changes; a proof that held may fail after an edit. Keep formal in
  regression with fixed time budgets and tracked status.

## Debugging a counterexample

1. Open the trace in the tool's waveform viewer; the trace starts from reset (check).
2. Verify each input in the trace against your assumptions; the tool may exploit a gap.
3. Decide the cause: real RTL bug, wrong assertion, missing assumption, wrong clock/reset setup.
4. Fix, rerun, and also check that the corresponding cover is still reachable.

## Related pages

[[verification/proving-checks-can-fail]], [[cadence/jaspergold-guide]], [[verification/assertions-sva]], [[synthesis/netlist-verification]],
[[synopsys/formality-guide]], [[cadence/conformal-guide]].
