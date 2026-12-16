# Stage entry and exit checklists: RTL freeze to tapeout

Use these as gates. A stage is done when every exit item is satisfied or has a written, owned
waiver. Items name the check, not one tool; commands per tool are in the tool guides.

## RTL ready for synthesis (RTL freeze)

- [ ] Lint: zero errors; every warning either fixed or waived with reason (see
  [[rtl/lint-and-static-checks]]).
- [ ] No inferred latches unless intended and marked; no combinational loops; no multiple drivers.
- [ ] CDC: every crossing has a documented synchronizer scheme; static CDC tool reports no
  unwaived violations (see [[rtl/clock-reset-cdc]]).
- [ ] Reset: all flops that need reset have it; reset deassertion synchronized per domain.
- [ ] Simulation: all tests in the regression pass with random seeds, with no `UVM_ERROR`,
  `UVM_FATAL` or assertion failures; the log has no unexpected warnings.
- [ ] Coverage: code coverage meets target (excluding justified holes) and functional coverage
  bins are hit (see [[verification/coverage-closure]]).
- [ ] No simulation-only constructs in synthesizable files (`initial`, `#delay`, `$display`,
  `force`) unless guarded by `ifndef SYNTHESIS` or equivalent.
- [ ] One file list, in compile order, version controlled; parameters have final values.

## Synthesis entry

- [ ] Libraries: target/link libraries for every corner exist and load without error.
- [ ] SDC: every clock defined; generated clocks; I/O delays; exceptions reviewed; `check_timing`
  clean (see [[synthesis/constraints-sdc]]).
- [ ] Power intent (UPF) loaded and consistent with the RTL hierarchy when used.
- [ ] Top module and parameters set; `elaborate` reports no unresolved references.

## Synthesis exit

- [ ] `check_design` (Synopsys) / `check_design` + `check_timing_intent` (Genus): no unresolved
  references, no unexpected undriven or unconnected ports, no combinational loops, no latches
  unless intended.
- [ ] Timing: WNS and TNS at the synthesis corner within budget; no unconstrained endpoints; path
  groups sane.
- [ ] Area and power within budget; clock gating inferred as expected.
- [ ] Netlist: no `assign` on ports (fix multiple port nets), legal names, no tri-states unless
  intended, no `dont_touch` surprises.
- [ ] Equivalence (RTL vs netlist) passes with the synthesis verification information loaded (see
  [[synthesis/netlist-verification]]).
- [ ] Outputs written: netlist, SDC, SDF if needed, DDC/db, scan definition, reports archived.

## Floorplan exit

- [ ] Die and core size from utilization target; aspect ratio justified.
- [ ] Macros placed with halos; channel widths checked; pins placed to match the connectivity.
- [ ] Power grid: rings, stripes, rails connect; no floating macros; static IR estimate acceptable.
- [ ] Early congestion estimate (global route) has no unmanageable hotspots (see
  [[physical/floorplanning]]).
- [ ] Netlist-to-floorplan consistency: all cells, ports and macros present; tap and endcap cells
  placed per rule.

## Placement exit

- [ ] Placement is legal (no overlaps, on sites, no off-grid cells).
- [ ] Congestion: overflow near zero; hotspots explained (see [[physical/placement]]).
- [ ] Timing after placement optimization: WNS/TNS close to target; high-fanout nets buffered;
  max transition, max capacitance and max fanout clean or near-clean.
- [ ] Scan chains reordered, no stale scan definition errors.
- [ ] Spare cells and tie cells placed as planned.

## CTS exit

- [ ] Clock tree built for every clock; skew, latency and transition within budget (see
  [[physical/clock-tree-synthesis]]).
- [ ] Clock gating cells, clock muxes and generated clocks handled; clock NDR/shielding applied.
- [ ] Hold timing fixed or planned in post-CTS optimization; setup not degraded beyond budget.

## Route exit

- [ ] All nets routed; zero shorts, zero opens; DRC violations zero in the tool's checker (see
  [[physical/routing-and-si]]).
- [ ] Antenna violations fixed; via and metal density rules met.
- [ ] Post-route timing with extracted RC (SPEF) at all corners/modes: setup and hold met, SI
  delta delay and noise included.

## Signoff exit

- [ ] STA signoff: all modes and corners, setup and hold, SI on, OCV/derates per foundry, zero
  unconstrained endpoints and zero unexpected `report_analysis_coverage` gaps (see
  [[synopsys/primetime-guide]], [[cadence/tempus-voltus-quantus-guide]]).
- [ ] Max transition, max capacitance, minimum pulse width, clock gating checks clean.
- [ ] Power: static and dynamic IR drop within limits; EM within limits.
- [ ] Physical verification: DRC, LVS, ERC, antenna, density clean with the foundry signoff deck.
- [ ] Equivalence: final netlist vs RTL (or vs synthesis netlist plus ECO verification) passes.
- [ ] Gate-level simulation of the signoff netlist with SDF for the agreed vectors passes, if
  required by the flow (see [[verification/gate-level-simulation]]).
- [ ] DFT: scan chains intact, test coverage meets target, test timing modes signed off.
- [ ] Documentation: known waivers list, open items, tool versions, run directory pointers.

## Waiver rules

A waiver names: the check and exact message or object, the reason it is safe, who approved it,
the scope (one instance, not a wildcard), and the date. A wildcard waiver on a whole module or a
whole message ID needs a stronger reason than a single-object waiver.

## Related pages

[[flow/overview]], [[flow/agent-playbook]], [[reference/rules-of-thumb]].
