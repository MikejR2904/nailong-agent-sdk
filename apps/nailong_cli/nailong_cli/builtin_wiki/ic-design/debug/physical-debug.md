# Physical design debug playbook: import, floorplan, placement, CTS, route and signoff problems

Order of attack: data and setup first, then geometry, then optimization quality. Save a database
at each stage so any problem can be reproduced from the last good state.

## Import / init

| Symptom | Cause | Action |
|---|---|---|
| netlist errors (`IMPVL-...` in Innovus) | unsupported syntax, escaped names, wrong top | `man <ID>`; regenerate a plain netlist; set top |
| library/LEF/NDM errors | wrong or incompatible versions, wrong order | use the flow kit pair; technology LEF first |
| unresolved cells | cell in netlist missing from LEF/lib | add library; check case and naming |
| no clocks | SDC not loaded or mode not in analysis view (`IMPCCOPT-4082` [V]) | fix MMMC/scenario and SDC |
| SDC errors | names not found | regenerate SDC from the synthesis output |

## Floorplan

- Cells or macros outside the core: check coordinates, units (microns vs DBU).
- Power connectivity: floating macro or std cell rows: PG check commands; check PG net names and
  global connections.
- Unplaceable pins: layer/track conflicts, too many pins on an edge.

## Placement

1. Look at the placement log for errors and the unplaced instance count (must be 0).
2. Legality check: overlaps, off-site, outside regions.
3. Congestion: hotspots vs macro positions and module clusters ([[physical/placement]]).
4. Timing: compare to synthesis numbers; large degradation = wire or constraint.
5. Scan: missing scan definition (`IMPSP-9099` [V]).
6. Runtime/memory blow-ups: check effort and hierarchy; try a smaller experiment.

## CTS

- Tree not built: clocks undefined or generated clocks missing; sinks excluded.
- Skew huge: macro latency unspecified or unbalanced subtrees: [[physical/clock-tree-synthesis]].
- Hold explosion after CTS: expected; fix hold with optimization; check skew and corner.
- Clock transition violations: buffer cell list, NDR.

## Routing

- Run the DRC checker immediately after route: counts by rule; plot locations.
- Clusters of shorts: local congestion; go back to placement ([[physical/routing-and-si]]).
- Opens: pin access problems at macros or blocked layers.
- Antenna: add diodes/jumpers.
- After repair, re-extract and re-time.

## Signoff mismatches

| Symptom | Likely cause |
|---|---|
| in-tool timing OK, signoff STA fails | different extraction engine, derates, SI, clock reconvergence |
| LVS fail | PG names, missing taps, shorts, macro netlist mismatch |
| DRC at signoff not seen in tool | rule deck differences; use signoff-aware ECO |
| IR drop fail | grid under-sized or hotspots: [[physical/power-integrity-and-signoff]] |
| equivalence fail after ECO | netlist change not captured; ECO script mismatch |

## Debug habits

- Plot: use the GUI to display congestion, density, timing paths, DRC markers.
- Compare to a prior good run: same scripts, one difference.
- Use `man <ID>` for Innovus messages [V]; ICC2 `man <ID>` [R].
- Keep a timeline of runs: change, result.
- Do not rerun the whole flow to test a small change: restart from the saved database of the stage.

## Related pages

[[cadence/innovus-errors]], [[synopsys/icc2-errors]], [[physical/timing-closure]], [[flow/agent-playbook]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
