# Routing, signal integrity and design-rule closure

Routing connects all pins with metal and vias under design rules. After routing, delays are real:
extract parasitics, rerun STA with crosstalk, and repair timing and DRC.

## Router stages

1. Global routing: assign nets to coarse routing regions (gcells); produce congestion estimates.
2. Track assignment: assign wires to tracks within regions.
3. Detailed routing: exact geometry, DRC-aware, via insertion.
4. Search and repair / ECO routing: fix shorts, spacing, min-area, via violations iteratively.
5. Post-route optimization: timing, SI, DRV, via doubling/redundancy, antenna fixing.

Commands: Innovus `route_design` (NanoRoute; legacy `routeDesign`), `opt_design -post_route`;
ICC2/Fusion `route_auto`, `route_opt`. See [[cadence/innovus-guide]], [[synopsys/icc2-fusion-guide]].

## Preparing for routing

- CTS done, clocks routed (often first, with NDR); power/ground connected; blockages and routing
  layers set (layer ranges for signal routing, preferred directions).
- Non-default rules for sensitive nets (wider spacing/width) and clock; layer assignment for long
  nets (higher layers have lower RC).
- Antenna rules loaded; diode cells available.
- Timing-driven and SI-driven routing enabled where available.
- Reasonable congestion at placement, else routing spends effort and fails.

## DRC categories

| Violation | Meaning | Remedy |
|---|---|---|
| Short | two nets touch | reroute; free congestion |
| Open | net not fully connected | reroute, check pin access, blockages |
| Spacing | metal too close | reroute; check NDR and via rules |
| Minimum area / width | wire piece too small | extend stubs; check via enclosure rules |
| Via / enclosure | via rule violation | via selection; ECO route |
| End-of-line, cut spacing, double patterning color conflicts (advanced nodes) | tech-specific | router handles; manual fix only if tool fails |
| Antenna | long metal connected to a gate before higher layers connect: charge damages oxide | insert diodes, add jumpers (route up and down), reorder layers |
| Density | too little/much metal per window | fill insertion, adjust |

Use the tool's DRC check, then foundry signoff DRC (Pegasus, IC Validator, Calibre) on streamed
layout. Fixing signoff DRC with ECO routes requires the same rule deck translated for the
router.

## Signal integrity (crosstalk)

- Coupling capacitance between neighbours: delta delay (setup/hold impact) and glitch noise.
- STA with SI: `si_enable_analysis true` in PrimeTime; SI delay calculation in Innovus/Tempus;
  needs coupled SPEF/extraction ([[synopsys/primetime-guide]]).
- Fixes: spacing (NDR), shielding, layer change, sizing the victim driver, buffer insertion to
  shorten the coupling length, rerouting aggressors; fix via ECO route and `opt_design -post_route`.

## EM and IR at routing level

Current density limits vs wire width: long fanout nets and clock/power nets; use wider wires or
parallel routes on offenders (reported by EM analysis).

## Post-route verification

1. Route log: zero shorts/opens/DRC; antenna clean.
2. Extraction with signoff engine (Quantus/StarRC), STA on all corners/modes with SI.
3. Timing/DRV fixes through ECO; re-extract after changes; iterate until clean.
4. LVS/ERC and formal equivalence after any netlist change from ECO.

## Typical failures

- Hundreds of DRC after route in a small region: local congestion; go back and reduce placement density
  there.
- Opens at macro pins: pin access or blockage covering the pin; check halos/blockages and layers.
- Timing worse post-route than post-CTS: coupling and detours; set timing/SI driven routing; fix with
  `opt_design -post_route`; check NDRs and layer assignment of critical nets.
- Via ladder or EM problems on clock/power: widen.

## Related pages

[[physical/timing-closure]], [[physical/power-integrity-and-signoff]], [[debug/physical-debug]],
[[cadence/innovus-errors]], [[synopsys/icc2-errors]].
