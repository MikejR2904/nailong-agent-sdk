# Cadence Innovus guide: MMMC setup, floorplan, power, place, CCOpt, route, optimize, signoff handoff

Innovus is Cadence's place-and-route system. Recent releases use the Stylus common UI (`set_db`,
`get_db`, underscore command names such as `place_opt_design`); older scripts use camelCase commands
(`placeDesign`, `optDesign`, `routeDesign`) and `setXxxMode`. Both appear in scripts and logs; confirm
the accepted names in your release with `help <command>` [R].

## 1. Initialization with MMMC

Multi-Mode Multi-Corner (MMMC) views carry the timing libraries, RC corners and constraint modes:

```tcl
read_mmmc design.mmmc.tcl      ;# defines libraries, corners, modes, analysis views
read_physical -lef {tech.lef cells.lef macros.lef}
read_netlist results/top.v -top top
init_design                    ;# legacy: set init_* variables then init_design
```

Inside the MMMC file: `create_library_set -name ss -timing {...}`, `create_rc_corner -name rcw
-qrc_tech ... / -cap_table ...`, `create_delay_corner -name ss_rcw -library_set ss -rc_corner rcw`,
`create_constraint_mode -name func -sdc_files {top.sdc}`, `create_analysis_view -name v_ss_func
-delay_corner ss_rcw -constraint_mode func`, then `set_analysis_view -setup {v_ss_func} -hold
{v_ff_func}` [R].

- Check: `check_design -type {netlist timing}` after init, `report_ccopt ...` is later. The netlist
  must match the LEF/lib cell names; mismatch gives unresolved cell errors (`IMPVL-...`, see
  [[cadence/innovus-errors]]).
- Libraries, LEF, QRC technology files come from the foundry flow kit; do not edit.

## 2. Floorplan and power

```tcl
create_floorplan -site core -core_size_by_utilization 60 -core_margin_by_side {10 10 10 10}
# legacy: floorPlan -site core -r 1.0 0.6 10 10 10 10
place_pin / edit_pin ...
add_rings -nets {VDD VSS} -layer {top M7 bottom M7 left M8 right M8} -width 2 -spacing 1
add_stripes -nets {VDD VSS} -layer M8 -direction vertical -width 1 -spacing 1 -set_to_set_distance 20
route_special -connect {block_pin core_pin} -nets {VDD VSS}
check_floorplan ; check_place
```

See [[physical/floorplanning]] for the decisions (utilization, macros, halos, pins).

## 3. Placement

```tcl
set_db place_global_timing_effort high        ;# timing driven [R]
set_db place_global_cong_effort high
place_opt_design                              ;# placement + pre-CTS optimization
# legacy:  placeDesign ; optDesign -preCTS
check_place ; report_congestion -hotspot
```

Reports: `report_timing`, `report_density`, `report_design -summary`. See [[physical/placement]].

## 4. Clock tree: CCOpt

```tcl
set_db cts_buffer_cells {...} ; set_db cts_inverter_cells {...}
create_ccopt_clock_tree_spec -file ccopt.spec      ;# or define manually
ccopt_design
# legacy: clockDesign / ccopt_design
report_ccopt_clock_trees ; report_ccopt_skew_groups
opt_design -post_cts -hold                         ;# legacy: optDesign -postCTS -hold
```

CCOpt builds and optimizes the tree together with timing. `IMPCCOPT-4082` ("no timing clocks
found") means the SDC defines no clocks [V]. See [[physical/clock-tree-synthesis]].

## 5. Routing

```tcl
set_db route_design_with_timing_driven true ; set_db route_design_with_si_driven true
route_design                                 ;# NanoRoute (legacy: routeDesign)
opt_design -post_route -setup -hold          ;# legacy: optDesign -postRoute
verify_drc ; verify_connectivity ; check_antenna
```

See [[physical/routing-and-si]].

## 6. Timing and extraction

- `extract_rc` (or `set_db extract_rc_engine post_route`), `time_design -post_route [-hold]`,
  `report_timing -early/-late`, SI: `set_db delaycal_enable_si true` [R].
- Signoff: write SPEF (`write_parasitics` / `extractRC` then `rcOut`), netlist (`write_netlist`), SDC,
  DEF (`write_def`), GDS (`write_stream`/`streamOut`), and run Tempus/PrimeTime for signoff
  [R].
- ECO: `ecoAddRepeater`, `ecoChangeCell` or Stylus `eco_...` commands and `opt_design -post_route`; keep
  the netlist and an ECO script in sync with the LEC flow: see [[synthesis/netlist-verification]].

## 7. Log and database habits

- Save a design after each major step: `write_db <dir>` (legacy `saveDesign`). Restore with
  `read_db` (legacy `restoreDesign`).
- Every message has an ID (`IMPxxx-nnn`, `NRIG-nnn`, `TCLCMD-nnn` ...). Search the log for `**ERROR`
  and `**WARN` markers; count by ID. `man <ID>` explains a message [V].
- Check the log for `IMPOPT`/`IMPSP` summary lines at each stage; read "Total runtime" and memory
  to spot regressions.

## Related pages

[[cadence/innovus-errors]], [[physical/placement]], [[physical/timing-closure]],
[[synopsys/icc2-fusion-guide]] (equivalent), [[reference/command-map]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
