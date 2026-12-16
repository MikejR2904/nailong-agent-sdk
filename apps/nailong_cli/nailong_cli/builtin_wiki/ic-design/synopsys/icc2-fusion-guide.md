# Synopsys IC Compiler II and Fusion Compiler guide: library, floorplan, place, CTS, route

IC Compiler II (`icc2_shell`) and Fusion Compiler (`fc_shell`) are block-level place-and-route tools
sharing one database (NDM, "New Data Model") and Tcl command set. Fusion Compiler adds a unified
synthesis-through-route flow with `compile_fusion`. Commands below are common usage and differ in
details by release; confirm with `man <command>` or `help` [R].

## 1. Design library and data

```tcl
create_lib -technology tech.tf -ref_libs [list std.ndm sram.ndm io.ndm] top_lib
read_verilog -top top results/top.v
link_block
read_parasitic_tech -layermap map.txt -tlup rcworst.tluplus -name rcworst   ;# tech parasitics [R]
read_sdc results/top.sdc
```

- Reference libraries are NDM (cell frames and timing via ``.lib``/``.db`` linked in). A cell
  without a physical view cannot be placed; a cell without a timing view cannot be timed.
- Technology: tech file `.tf`, layer map, TLU+ or the vendor `.itf`-derived parasitics, routing
  rules. The foundry flow kit provides these: do not edit them.
- Save blocks regularly: `save_block -as <name>` after each stage so a failure can restart from a
  known point.

## 2. Floorplan and power plan

```tcl
initialize_floorplan -core_utilization 0.6 -side_ratio {1 1} -core_offset {10 10}
# or  -boundary {{0 0} {800 800}}
place_pins -self                                   ;# or create_placement then place_pins
create_placement -floorplan                        ;# coarse placement to guide macro and pin placement [R]
# macros: set_macro_relative_location / create_keepout_margin
create_pg_ring_pattern / compile_pg -strategies ... ;# power grid [R]
check_pg_drc ; check_pg_connectivity
```

See [[physical/floorplanning]] for decisions (utilization, macro placement, pin placement, power
plan).

## 3. Placement and optimization

- Fusion Compiler: `compile_fusion` (synthesis plus placement) then `place_opt` stages (set by
  options `-from`, `-to`); ICC2: `place_opt`. Under the hood: initial placement, timing-driven
  placement, congestion-driven placement, optimization (sizing, buffering, restructuring),
  legalization.
- Key settings: `set_app_options -name place.coarse.congestion_driven_max_util -value 0.8`,
  `place_opt.congestion.effort`, timing-driven mode, `set_scenario_status`, scan reordering
  (`set_scan_configuration`, `place_opt` option) [R].
- Check: `check_legality -verbose`, `report_congestion -rerun_global_router`, `report_qor -summary`,
  `report_timing`, `report_utilization`.

## 4. CTS

```tcl
set_clock_tree_options ...                  ;# or CTS app options [R]
clock_opt -from build_clock -to route_clock   ;# build and optimize the clock tree
report_clock_qor -type summary ; report_clock_qor -type local_skew
```

- CTS needs clocks defined (SDC), clock NDRs (non-default routing rules for wider spacing/width),
  buffers/inverters list, and usually a sink latency target. After CTS, clocks are propagated and
  hold fixing starts. See [[physical/clock-tree-synthesis]].
- `clock_opt` also optimizes timing around the clock (useful skew, hold fixing).

## 5. Routing

```tcl
route_auto                                  ;# global, track assign, detail route [R]
route_opt                                   ;# post-route optimization (timing, DRC, SI)
check_routes ; check_lvs
```

- Check for shorts, opens, spacing and via DRC violations with `check_routes`; antenna with route
  repair. See [[physical/routing-and-si]].

## 6. Signoff handoff

`write_verilog -include {...}`, `write_def`, `write_parasitics -format spef` (via extraction
signoff engine), `write_sdc`, `write_gds`/`write_oasis` for streaming. Signoff STA in PrimeTime with
signoff extraction (StarRC); signoff ECO flows (`signoff_eco`-style commands with PrimeTime) [R]. See
[[physical/power-integrity-and-signoff]].

## 7. Reports to read at every stage

1. Library and read errors (setup), `check_design -checks pre_placement_stage` or the equivalent
   stage check [R].
2. `report_qor`, `report_timing -max_paths 10`, `report_constraints -all_violators`.
3. `report_congestion`, `check_legality`, `report_utilization`.
4. Clock: `report_clock_qor`, `report_clock_timing`.
5. Power: `report_power`.

## 8. Common workflow patterns

- Multi-corner multi-mode: scenarios (`create_scenario`, `set_scenario_status -active`) with
  per-scenario SDC, corner and parasitics; keep the active set small during early stages and enable
  all for signoff-quality steps.
- Hierarchical: abstracts (`create_abstract`) for blocks when budgeting top-level; see
  [[physical/floorplanning]].
- Reproducibility: record app options (`report_app_options -non_default`) in each log.

## Related pages

[[synopsys/icc2-errors]], [[physical/placement]], [[physical/timing-closure]],
[[cadence/innovus-guide]] (equivalent), [[reference/command-map]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
