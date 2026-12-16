# Rules of thumb and typical numbers (starting points, not rules)

Numbers depend on the process node, library and project. When a project document gives a value,
use it. State when you use a rule of thumb. All values are starting points [R].

## Design and RTL

- Logic depth per cycle: choose the clock period then budget roughly 10 to 25 gate delays per cycle
  for a mainstream standard-cell flow; fewer for very high frequency.
- Fanout: keep register fanout under about 16 to 32 before buffering; very high fanout nets (resets,
  enables, scan) are buffered by dedicated steps.
- Reset synchronizers: two flops minimum; three for very high frequency or low-failure-rate needs.
- Pipeline when the longest path exceeds the budget by more than the tool can recover (about 10 to
  15 percent from sizing and effort).

## Synthesis

- Target the synthesis clock period a little tighter than signoff (5 to 10 percent) to leave room
  for wire and CTS effects; physical-aware synthesis reduces the gap.
- Clock uncertainty pre-CTS: includes expected skew plus jitter; post-CTS: jitter and a small margin.
- Expect area growth after placement and CTS of 5 to 20 percent from buffers and hold fixes.
- If more than about 20 percent of paths fail after the first compile, suspect constraints or library.

## Floorplan and placement

- Standard-cell utilization 60 to 75 percent at start (lower with high pin density).
- Routing congestion: aim for near zero overflow at placement; isolated small hotspots tolerable.
- Macro channels: wide enough for the routes (several tracks per net crossing).
- Leave 10 to 20 percent of area for ECOs and CTS in early floorplans.

## CTS

- Local skew target typically tens of picoseconds in advanced nodes; global skew bigger.
- Clock tree power: 20 to 40 percent of dynamic power is common; use gating.
- Use dedicated clock buffers/inverters with balanced rise/fall.

## Timing closure

- Fix design-rule violations before timing; fix setup before hold; run hold last after CTS and route.
- Typical OCV/derate or LVF margin is project and node specific: do not invent one; use the foundry
  signoff recipe.
- Setup margins in early stages (pre-route) for wire and SI uncertainty: a few percent of the period,
  then reduce as data becomes real.

## Verification

- Random regression: many seeds per test; coverage closure typically needs multiples of the
  first-pass runs. Track bug-discovery rate.
- Code coverage targets: 95 to 100 percent line/branch with explained exclusions; functional coverage
  100 percent of the plan.
- Gate-level simulation: selected tests only, not the full regression.

## Power

- Clock gating often yields the largest dynamic reduction (tens of percent in register-heavy blocks).
- Multi-Vt can cut leakage substantially for a small timing cost if slack exists.
- Static IR drop target: a few percent of Vdd; dynamic often a larger allowance (project spec).

## Related pages

[[flow/checklists]], [[synthesis/optimization-playbook]], [[physical/floorplanning]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
