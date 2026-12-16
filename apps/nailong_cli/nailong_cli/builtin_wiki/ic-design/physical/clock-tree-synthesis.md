# Clock tree synthesis (CTS): goals, setup, useful skew, debug and verification

CTS builds the clock distribution network so all sequential cells receive the clock with controlled
skew, latency, transition and power. Before CTS, clocks are ideal; after CTS, they are propagated.

## Goals and metrics

- Skew: arrival difference among sinks that interact (local skew matters more than global).
- Latency (insertion delay): clock source to sink; affects I/O timing and clock-domain matching.
- Transition at sinks and along the tree within limits.
- Power: clock tree can be a third of dynamic power; fewer buffers, clock gating at higher levels, multi-
  bit flops.
- Robustness: OCV sensitivity, duty cycle/min pulse width, electromigration on clock nets,
  crosstalk (shielding), IR drop.

## Setup checklist

- SDC clocks defined; generated clocks and gated clocks recognized (a missing `create_clock` yields
  messages like `IMPCCOPT-4082` "no timing clocks found" [V]).
- CTS cells: allowed buffers/inverters and clock-gating cells (clock-specific cell list: balanced rise/fall,
  EM-capable), non-default rules (NDR: wider width and spacing on the top levels), shielding
  options, layers for clock routing (upper layers for lower RC).
- Sink latency targets or balancing groups for macros with internal clock latency (`set_clock_latency` on
  macro pins, "insertion delay" models); exclude pins that must not be balanced (stop pins,
  float pins, ignore pins).
- Constraints for skew/latency/transition targets.
- Placement legal and optimized before CTS; hold fixes come after.

## Flow

Innovus: `create_ccopt_clock_tree_spec`, `ccopt_design`, reports `report_ccopt_clock_trees` and `report_ccopt_skew_groups`.
ICC2/Fusion: `clock_opt` stages (build, route, optimize), reports `report_clock_qor`. See
[[cadence/innovus-guide]], [[synopsys/icc2-fusion-guide]].

Typical steps: cluster sinks, build the tree (H-tree, multi-level or mesh), insert clock gates at the
right level, balance, route clock nets with NDRs, optimize (useful skew, sizing), then hold
optimization.

## Useful skew

Intentionally offsetting clock arrival to borrow time from a path with slack to one that lacks it.
Good for: tight setup-critical paths between neighbouring registers when the adjacent paths have
slack. Cost: hold on the other side, and complexity. Use the tool's concurrent clock/data
optimization; check with `report_timing` that hold is still met everywhere. Not for paths feeding
I/O ports or crossing to other clocks without checking.

## Clock gating in CTS

Gating cells are balanced as part of the tree; the enable setup check at the gate (clock gating
check) uses the clock arrival at the gate, which is earlier than at the leaf: enables need to arrive
early. See [[debug/timing-debug]].

## Verification after CTS

1. Skew and latency reports per clock and per skew group; max and min insertion delay.
2. Transition and fanout (max transition, max cap) clean on clock nets.
3. Timing: setup and hold with propagated clocks; compare with pre-CTS numbers.
4. Clock tree structure: sink count equals register count; no unclocked flops; no unexpected
   branches.
5. Min pulse width, duty cycle, clock gating checks.
6. Clock power estimate.

## Problems and fixes

| Symptom | Likely cause | Fix |
|---|---|---|
| high skew between two blocks | different latency of macros/subtrees; hierarchical clock domains unbalanced | set insertion delay for macros, balance groups, allow top-level balancing |
| setup got worse after CTS | clock latency imbalance, clock uncertainty change, long clock path for launching flop | useful skew, adjust uncertainty to post-CTS values, resize |
| huge hold violations | short paths with large skew | fix with hold buffering after CTS; reduce skew; check delay corner |
| tree not built for some clock | clock not defined, generated clock misdefined, sink blocked by `stop` pin | fix SDC; review exclude pins |
| CTS failure at placement | congestion or lack of legal locations for cells | free space near sinks; reduce density |
| clock power too high | too many buffers, no gating, wide NDR | gating, multi-bit flops, relax NDR, fewer levels |
| IR drop/EM on clock | high toggle with weak PG | strengthen PG near clock buffers; spread |

## Related pages

[[physical/placement]], [[physical/timing-closure]], [[physical/routing-and-si]], [[rtl/clock-reset-cdc]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
