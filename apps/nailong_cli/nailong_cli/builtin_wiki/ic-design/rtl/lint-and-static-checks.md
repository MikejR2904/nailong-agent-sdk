# RTL lint and static checks: what to run, what the findings mean, how to waive

Static checks catch classes of bugs without a testbench: structure, style, synthesizability, CDC,
reset, power intent. Run them at every RTL change and gate the regression on them.

## Tools

- Synopsys: SpyGlass (lint, CDC, reset, power, constraints, DFT readiness) and VC SpyGlass; see
  [[synopsys/spyglass-guide]].
- Cadence: HAL (lint, part of the Xcelium/Conformal family) and Conformal CDC / Conformal LP for
  clock and low-power checks.
- Free or simulator checks: the compiler warnings themselves (VCS `+lint=all`, Xcelium `-hal`,
  Verilator `--lint-only -Wall` [R]) are a cheap first pass. See [[reference/open-source-flow]].

## What good lint covers

| Category | Examples | Why it matters |
|---|---|---|
| Synthesizability | initial blocks, delays, unsupported constructs | simulation differs from silicon |
| Latches | incomplete case or if, missing default | unintended storage, timing and test problems |
| Combinational loops | feedback without a register | oscillation, STA failures |
| Width and sign | truncation, extension, signed/unsigned mix | silent wrong values |
| Multiple drivers, undriven nets | two assigns to one signal; floating input | contention or X |
| Unused or undriven | unused ports, signals, parameters | dead logic or a missing connection |
| FSM | unreachable states, no reset state, no default | stuck or illegal states |
| Clock/reset | gated clock from logic, async reset used as data, mixed edges | CDC and timing hazards |
| Naming and style | module/file names, port order, naming rules | maintainability |
| Simulation races | blocking assigns in clocked code, mixed assignments | different results per simulator |

## Reading findings

1. Sort by severity then count by rule. A rule that fires 500 times is usually one coding habit
   to fix once (for example, bare integer widths), not 500 bugs.
2. Open the exact line and decide: real defect, intentional pattern, or tool limitation.
3. Fix real defects in RTL. For intentional patterns add a short in-code comment and a waiver.
4. Re-run; confirm the rule count dropped for the right reason.

## Findings that should never be waived without a deep reason

- Combinational loop, multiple drivers, latch you did not mean to create.
- Unsynchronized clock-domain crossing.
- Reset not reaching a flop that needs it.
- Width truncation of an address, index or count.
- Unreachable state in an FSM that drives the interface.

## Waiver quality

A good waiver: rule ID, exact instance or line, one-sentence reason in design terms ("sync
chain: second flop of a 2-flop synchronizer, first stage fan-out is one"), approver, date. Keep
waivers in a version-controlled file, not in the GUI. Review them when RTL changes: a waiver on a
line that moved or was rewritten may now hide a new bug.

## Making lint useful in a regression

- Run lint before simulation: it is faster and stops obviously broken RTL.
- Fail on any new error and on a rise in the warning count per rule against a stored baseline.
- Version-control the rule set and keep it stable across the project; changing it silently moves
  the goalposts.
- Run lint on the post-synthesis netlist for a small set of structural rules (unresolved
  references, tie cells, power structures) separate from RTL rules.

## Related pages

[[rtl/coding-guidelines]], [[rtl/clock-reset-cdc]], [[flow/checklists]], [[synopsys/spyglass-guide]],
[[verification/strategy]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
