# Power integrity and physical signoff: IR drop, EM, DRC, LVS, antenna, density, final checks

## Power integrity

- IR drop: voltage drop across the power grid reduces supply at cells, slowing them and risking
  failure. Static IR uses average current; dynamic IR uses time-varying current with decap and
  package inductance.
- Limits: typically a few percent of Vdd (set by the project and node); analyze at worst-case
  activity and corner.
- Inputs: PG netlist/geometry, cell power models, activity (VCD/FSDB/SAIF or vectorless), package
  model, decap cells, frequency, extraction.
- Fixing: add or widen stripes and rails, add vias, add decap near high-switching regions, spread
  hot clusters, stagger clocks/clock gating enables, increase bump/pad count, reduce activity.
- Check scan shift power: shifting toggles many flops and may violate IR in test mode.
- Tools: RedHawk, Voltus. Both need correct PG connectivity; floating nets give nonsense
  results.

## Electromigration (EM)

- Current density in wires and vias vs limits; applies to power, clock and high-activity signal
  nets. Reports list segments over limit: widen, parallel vias, route on thicker layers, reduce
  load, reduce activity or frequency.

## Physical verification

| Check | What | Typical inputs |
|---|---|---|
| DRC | geometric design rules | GDS/OASIS, foundry DRC deck |
| LVS | layout vs schematic (netlist) equivalence | GDS, netlist with power, LVS deck |
| ERC | electrical rules: floating gates/wells, power shorts | LVS deck |
| Antenna | process charge on gates | antenna rules |
| Density / fill | metal and poly density windows; dummy fill | fill deck |
| Latch-up/tap rules | well tap spacing | included in DRC |

- LVS needs the netlist to include power connections (PG netlist, `-pg`/`-include_pg` outputs from
  the implementation tool) and macro netlists/GDS.
- LVS failure patterns: pin/net name mismatch, missing taps/ties (floating wells), merged nets
  from shorts, device mismatches for macros, power names differing between netlist and layout.
- DRC failures: read the rule name; many cluster in one area (congestion, macro corner,
  fill misalignment). Fix in the layout tool with ECO routing; re-run signoff DRC.

## Signoff timing recap

All corners/modes, setup and hold with SI, OCV/LVF derating, clock gating, min pulse, DRVs, no
unconstrained endpoints. See [[synopsys/primetime-guide]], [[cadence/tempus-voltus-quantus-guide]].

## Last equivalence and simulation checks

- Equivalence: final netlist vs RTL (or vs post-synthesis with ECO verification).
- Gate-level simulation with SDF for agreed tests.
- DFT: scan chains intact, ATPG patterns simulated on the final netlist.

## Tapeout package

- Final GDS/OASIS with checks passing; reports for DRC, LVS, antenna, density; timing signoff
  summary; power and IR/EM summary; waiver list with approvals; tool versions and library/PDK
  versions; ECO log; formal equivalence report; DFT/ATPG coverage report.
- Streamout settings: layer map, text/label handling, cell names, units, top cell name.

## Related pages

[[physical/routing-and-si]], [[physical/timing-closure]], [[flow/checklists]], [[physical/low-power-implementation]].
