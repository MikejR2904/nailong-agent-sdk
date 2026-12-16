# Synopsys Design Compiler guide: setup, read, constrain, compile, report, write

Design Compiler (`dc_shell`, Tcl) maps RTL to a gate netlist. Topographical mode (`dc_shell -topo`
or `-topographical_mode`) uses placement-aware wire estimates and matches layout timing better than
wire-load models. Fusion Compiler and DC NXT are successors with more physical awareness; the flow
shape is the same. Commands are common usage; confirm options with `man <command>` [R].

## 1. Setup (`.synopsys_dc.setup` and run script)

```tcl
set_app_var search_path   [list . ./rtl ./libs]
set_app_var target_library [list slow_typ.db]          ;# cells the mapper may use
set_app_var link_library   [list * slow_typ.db sram.db] ;# resolve references; * = memory designs
set_app_var symbol_library [list slow_typ.sdb]
define_design_lib WORK -path ./work
```

- `target_library` = what the mapper uses; `link_library` = everything the design may reference
  (std cells, macros, IP). The `*` entry means "designs already in memory". Missing the macro lib in
  `link_library` is the common cause of unresolved references (`LINK-5`, see
  [[synopsys/design-compiler-errors]]).
- Topographical mode also needs the physical library (Milkyway reference or NDM: `create_lib`/
  `create_mw_lib`), the technology file, and TLU+ parasitic tables (`set_tlu_plus_files`) [R].
- Log the tool version and library list at the top of each run.

## 2. Read and elaborate RTL

```tcl
analyze   -format sverilog -library WORK [list pkg.sv a.sv b.sv top.sv]
elaborate top -library WORK -parameters "WIDTH=32"
current_design top
link
check_design > reports/check_design_pre.rpt
```

- `analyze` parses; `elaborate` builds the design with parameters and infers registers, latches and
  memories; read the elaboration log for inferred storage (flops vs latches) and for removed
  logic. `read_verilog`/`read_sverilog` is the one-step alternative without elaboration
  parameters.
- File order: packages first. A file listed twice produces an error that the file is redefined
  [V].
- After `link`, make sure there are no unresolved references: DC reports "Design 'X' has 'N'
  unresolved references" [V]; run `link` again for detail.

## 3. Constraints

```tcl
create_clock -name clk -period 1.2 [get_ports clk]
set_clock_uncertainty 0.1 [get_clocks clk]
set_clock_transition 0.1 [get_clocks clk]
set_input_delay  0.4 -clock clk [remove_from_collection [all_inputs] [get_ports clk]]
set_output_delay 0.4 -clock clk [all_outputs]
set_driving_cell -lib_cell BUFX2 [all_inputs]
set_load 0.05 [all_outputs]
set_max_fanout 16 [current_design]
```

Or `source top.sdc`/`read_sdc top.sdc`. Constraints are the whole spec of timing for the tool:
see [[synthesis/constraints-sdc]]. `check_timing` and `report_clock` before compile; `report_port
-verbose` to see what was applied.

## 4. Compile

| Command | Use |
|---|---|
| `compile` | basic, lower effort |
| `compile_ultra` | standard high-quality flow (datapath optimization, boundary optimization, auto-ungrouping of small hierarchies) |
| `compile_ultra -no_autoungroup` | keep hierarchy when hierarchical flows or constraints need it |
| `compile_ultra -timing_high_effort_script` | more timing effort on hard designs |
| `compile_ultra -retime` | register retiming (sequential balancing) |
| `compile_ultra -gate_clock` | insert clock gating from enables |
| `compile_ultra -scan` | map scan-ready flops when doing DFT in compile |
| `compile_ultra -spg` | physical guidance (Design Compiler Graphical / topographical); closer to layout |
| `compile_ultra -incremental` | continue from a mapped netlist; use to fix after constraint change |

Typical steps: compile, then `compile_ultra -incremental` for remaining violations; keep an
unconstrained `set_max_area 0` unless area is a hard target.

## 5. Optimization controls

- `group_path -name crit -weight 5 -critical_range 0.3 -to [...]` focus effort on a group; the
  critical range extends optimization to near-critical paths.
- `set_cost_priority`, `set_max_delay`/`set_min_delay` for specific paths, `set_dont_touch` and
  `set_dont_use` to protect or exclude cells, `set_ungroup`/`ungroup` to flatten, `set_size_only`.
- `set_clock_gating_style`, `set_fix_hold` (hold fix belongs mostly after CTS, in physical design).
- `set_leakage_optimization true` and `set_dynamic_optimization true` to include power in the
  cost [R]. Multi-Vt libraries need leakage optimization on.
- `set_host_options -max_cores N` for multi-core.

## 6. Reports (always read in this order)

1. `check_design`: unresolved references, unconnected ports, multiple drivers, loops, latches.
2. `check_timing`: unconstrained endpoints, missing clocks, loops.
3. `report_constraint -all_violators`: what fails (setup, hold, max_transition, max_capacitance,
   max_fanout, area).
4. `report_qor`: WNS, TNS, number of violating paths, area, levels.
5. `report_timing -path full_clock_expanded -nets -input_pins -max_paths 10`: details.
6. `report_area -hierarchy`, `report_power`, `report_clock_gating`, `report_resources`,
   `report_cell`, `report_reference`.

## 7. Write outputs

```tcl
change_names -rules verilog -hierarchy
set_fix_multiple_port_nets -all -buffer_constants
write -format verilog -hierarchy -output results/top.v
write -format ddc     -hierarchy -output results/top.ddc
write_sdc results/top.sdc
write_sdf results/top.sdf        ;# optional, for gate-level simulation
write_scan_def / write_test_protocol  ;# when DFT was inserted
```

- `set_fix_multiple_port_nets` removes `assign` statements between ports in the netlist so
  place-and-route and equivalence tools do not choke.
- Use the written `top.sdc` for downstream tools, not the original, so derived constraints match
  the netlist.
- Write the SVF (set before compile with `set_svf results/top.svf`) so Formality can follow
  transformations; see [[synopsys/formality-guide]].

## 8. Hierarchical flow

For large designs: budget with `set_budget`/`characterize`, compile blocks with their budgets,
write each block's `ddc`, then assemble at top with `compile_ultra -no_autoungroup` and top-level
constraints. Check that boundary constraints agree (clock and I/O delays at block boundary).

## Related pages

[[synopsys/design-compiler-errors]], [[synthesis/synthesis-guide]], [[synthesis/constraints-sdc]],
[[synthesis/optimization-playbook]], [[debug/synthesis-debug]], [[cadence/genus-guide]] (equivalent).

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
