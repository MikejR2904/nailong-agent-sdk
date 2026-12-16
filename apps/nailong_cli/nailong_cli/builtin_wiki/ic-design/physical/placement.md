# Physical placement: global and detailed placement, timing and congestion, legalization, debug

Placement assigns every standard cell a legal position on a row and site. It decides wire length,
congestion and most of the timing, and is the step where post-synthesis timing becomes real.

## Stages inside placement

1. Initial/coarse global placement: analytical placement spreads cells to minimize wirelength while
   keeping density bounded; macros and blockages respected.
2. Timing-driven placement: nets on critical paths get more weight so their cells are pulled close;
   needs correct constraints and scenario setup.
3. Congestion-driven placement: estimates routing demand from a quick global route and inflates cell
   area or spreads cells in hot regions.
4. Pre-CTS optimization: buffering of high-fanout nets, sizing, restructuring, Vt swapping, logic
   cloning; useful skew is later.
5. Legalization: snap to rows and sites, remove overlaps, respect fixed and padded regions.
6. Detailed placement and refinement: small local moves to reduce wirelength after legalization.
7. Scan chain reordering and spare/tie cell handling when required.

Commands: Innovus `place_opt_design` (legacy `placeDesign` + `optDesign -preCTS`);
ICC2/Fusion `place_opt` / `compile_fusion`. See [[cadence/innovus-guide]],
[[synopsys/icc2-fusion-guide]].

## Before placing: checks

- Constraints loaded, all scenarios active as intended, clocks ideal or propagated per flow stage.
- Floorplan legal: macros fixed, blockages, rows, pin positions: [[physical/floorplanning]].
- Scan definition loaded if scan reordering is on (missing scan data triggers messages like
  `IMPSP-9099` [V]).
- Don't-touch/don't-use lists loaded; tie cells and spare cells strategy decided.
- Utilization and density targets set.

## Congestion

- Metrics: overflow percentage (routing demand over capacity per gcell), hotspot map, horizontal
  vs vertical, by layer. Near zero total overflow at placement is the goal; small isolated hotspots
  can be fixed in route.
- Causes: high local cell density, high pin density (small cells with many pins, wide muxes),
  narrow macro channels, blocked layers (power stripes, blockages), long nets crossing a region.
- Remedies, cheapest first:
  1. Reduce placement density in the region: placement blockage (soft/partial), `set_density` area,
     lower utilization.
  2. Cell padding on pin-dense cells or inflation of dense modules.
  3. Move or re-orient macros, widen channels, add halos.
  4. Reduce pin density: avoid high-fanin cells, use library variants with fewer pins or better pin access.
  5. Fix logical congestion in RTL (a huge mux or crossbar): restructure.
  6. Power grid: fewer/wider stripes consume tracks; adjust grid.
  7. Route constraints: layer assignments, NDR usage that inflates track use.

## Timing during placement

- Check WNS/TNS after placement optimization per scenario; focus on paths to macros and across
  long distances (wire delay), and on high-fanout nets.
- If the same paths fail pre- and post-placement: logic depth problem -> RTL or constraints.
- If paths pass synthesis but fail after placement: wire delay -> floorplan, macro placement,
  physical-aware synthesis, pipeline across long distances.
- Max transition/capacitance violations on long nets: buffering; check max limits are sensible.
- Use `report_timing -nets` or equivalent to see per-stage wire delay and fanout.

## Legalization

- Illegal placement shows as overlaps, off-site cells or cells in blockages. Causes: density too
  high, large padding, fixed regions too tight, row direction mismatches, multi-height cells. Fix by
  lowering density or releasing constraints; run `check_place` / `check_legality` and read the list.
- After legalization re-check timing: moved cells change delay.

## Spare cells, tie cells, tap cells, fillers

- Tap/endcap before placement; spare cells distributed for ECOs (functional gates and flops) as
  per methodology; tie cells close to loads; decap/filler at the end after routing/signoff.

## Scan reordering

Reorder scan flops within chains to shorten scan wiring after placement; requires scan definition
and allowed ordering; changes chain wiring, which must match the ATPG model: verify with chain
tests ([[dft/scan-and-atpg]]).

## Optimization knobs (names vary; see tool pages)

Timing-driven effort, congestion effort, max density, cell padding, `place_opt` incremental,
hold fixing delayed until after CTS, multi-bit flop banking (reduces clock power and
area), clock-gating-aware placement, useful-skew awareness, macro-aware placement.

## Debug checklist

1. Placement log: any errors, skipped cells, unplaced instances count (must be 0).
2. Density map and congestion map: hotspot location vs macro and module.
3. Utilization: actual vs target after fixed objects.
4. Timing: worst paths, distance, fanout; compare to synthesis numbers.
5. High-fanout nets (resets, enables) are buffered later by their dedicated steps; do not read their
   violations as a placement failure.
6. Compare two placements with the same inputs: results should be repeatable within noise; large
   run-to-run differences point to an unstable constraint/floorplan situation.

## Related pages

[[physical/floorplanning]], [[physical/clock-tree-synthesis]], [[physical/timing-closure]],
[[debug/physical-debug]], [[flow/checklists]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
