# Cadence Genus guide: read, elaborate, constrain, syn_generic, syn_map, syn_opt, reports, write

Genus is Cadence's RTL synthesis solution (`genus`, Tcl). Current releases use the Stylus common UI
(`set_db`, `get_db` object model); older "legacy UI" scripts use `set_attribute`, `get_attribute`.
Start with `genus -help` and `help <command>`; confirm everything below against your version [R].

## Setup and read

```tcl
set_db init_lib_search_path {./lib}
set_db init_hdl_search_path {./rtl}
read_libs {slow.lib sram_slow.lib}
read_physical -lef {tech.lef stdcells.lef}       ;# optional for physical-aware synthesis (iSpatial)
read_hdl -sv {pkg.sv a.sv top.sv}                ;# packages first
elaborate top
check_design -unresolved
read_sdc top.sdc
check_timing_intent
```

- `read_hdl` parses RTL; `elaborate` builds the design and infers registers, latches and
  memories. Read the elaboration log for removed registers and inferred latches (see
  [[cadence/genus-errors]]).
- `check_design -unresolved` lists unresolved modules; `check_design` alone reports unconnected
  ports, multiple drivers, loops, undriven signals.
- `check_timing_intent` reports constraint problems (unconstrained, conflicts).

## Synthesis steps

```tcl
set_db syn_generic_effort medium
set_db syn_map_effort     medium
set_db syn_opt_effort     medium
syn_generic       ;# technology-independent optimization
syn_map           ;# map to library cells
syn_opt           ;# incremental optimization (timing, area, power)
```

- Each step has its own effort attribute (low/medium/high) [V]; `syn_generic`, `syn_map`, `syn_opt`
  are the three stages. A single command `synthesize -to_mapped` runs them in sequence [R].
- Physical-aware flow (iSpatial) uses the same steps with LEF/QRC and placement information
  (`syn_opt -spatial`/`syn_opt -physical`) [R]; it correlates better with Innovus.
- Retiming: `set_db retime true` on the design or modules before `syn_map`/`syn_opt` [R]; check
  equivalence with the tool-provided LEC files.
- Clock gating: `set_db lp_insert_clock_gating true` before elaboration [R]; reports with
  `report_clock_gating`.
- Keep or remove unused registers: `set_db hdl_preserve_unused_registers true` keeps what
  `CDFG-508` would remove [V].
- Hierarchy: `set_db auto_ungroup none|both` or `ungroup`; `set_db preserve true` on a module to keep it
  [R].
- DFT: `set_db dft_scan_style muxed_scan`, `define_shift_enable`, `syn_map` with scan mapping,
  `connect_scan_chains`; see [[dft/scan-and-atpg]].

## Reports

```tcl
report_timing -max_paths 10 > reports/timing.rpt
report_qor > reports/qor.rpt
report_area > reports/area.rpt
report_power > reports/power.rpt
report_gates > reports/gates.rpt
report_clock_gating, report_hierarchy, report_summary
```

Read in order: `check_design`, `check_timing_intent`, constraint violations, QoR summary, worst
paths, area by hierarchy, power. See [[debug/synthesis-debug]].

## Outputs

```tcl
write_hdl > out/top.v
write_sdc > out/top.sdc
write_design -innovus -basename out/top     ;# netlist + SDC + scripts for Innovus
write_do_lec -golden_design rtl -revised_design out/top.v > out/lec.do   ;# for Conformal [R]
write_sdf > out/top.sdf
```

- Use the written SDC downstream (after Genus transformations), as with Design Compiler.
- Generate LEC (equivalence) information with the synthesis run itself, so equivalence checking can
  follow retiming, constant propagation and register merging. See [[cadence/conformal-guide]].

## Log reading

Search the log for `Error`, `Warning` and message IDs in square brackets like `[CDFG-372]` [V]; count
by ID. Messages end with the ID, e.g. `Bitwidth mismatch in assignment. [CDFG-372]`. The summary
at the end of the log counts errors and warnings.

## Practical rules

- One script, version controlled, with all `set_db` settings; log the tool version.
- Save intermediate databases (`write_db`) after each step for restart.
- Check the generic netlist QoR early; if `syn_generic` already fails timing hugely, look at RTL
  and constraints before tuning effort.

## Related pages

[[cadence/genus-errors]], [[synthesis/synthesis-guide]], [[synthesis/optimization-playbook]],
[[synopsys/design-compiler-guide]] (equivalent), [[reference/command-map]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
