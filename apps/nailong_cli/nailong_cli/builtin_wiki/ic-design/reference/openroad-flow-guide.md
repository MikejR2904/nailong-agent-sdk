# OpenROAD-flow-scripts guide: settings, outputs and what to do when a stage fails

Use when running RTL to GDS with Yosys, OpenROAD and KLayout through OpenROAD-flow-scripts (ORFS).
Variable names, defaults and file names tagged `[S:orfsdocs]` were read in the ORFS documentation in
December 2026. No open tool was run for this page: symptom advice is `[R]` or general method.
Tags are explained in [[start-here]].

## Minimal configuration

`config.mk` for one design:

```
export DESIGN_NAME   = my_top
export PLATFORM      = sky130hd
export VERILOG_FILES = $(sort $(wildcard ./designs/src/my_top/*.v))
export SDC_FILE      = ./designs/sky130hd/my_top/constraint.sdc
export CORE_UTILIZATION = 40
```

Run `make DESIGN_CONFIG=./designs/sky130hd/my_top/config.mk`. A setting on the command line wins; an
environment variable works only where the makefile uses `?=` [S:orfsdocs]. Use `FLOW_VARIANT` to keep
two experiments in separate directories [S:orfsdocs]; otherwise the second overwrites the first.

## Outputs: which file answers which question

Paths follow `<kind>/<platform>/<design>/<variant>/` with kind `logs`, `results`, `reports` or
`objects` [S:orfsdocs]. The number at the start of the file name is the stage: 1 synthesis, 2
floorplan, 3 placement, 4 clock tree, 5 routing, 6 finish [S:orfsdocs]. File names change between
versions: list the directory.

| Question | Look at |
|---|---|
| Did synthesis read all modules, how many cells | `1_*yosys*` log, `synth_stat.txt`, `synth_check.txt` |
| Is it congested | `congestion.rpt` and the global route log |
| Is routing clean | `5_route_drc.rpt` (empty means clean) |
| Antenna problems | `antenna.log` |
| Final timing, power, area | `6_report` log |
| Final data | `6_final.gds`, `6_final.v`, `6_final.sdc`, `6_final.spef` |

`make gui_final` opens the finished layout [S:orfsdocs].

## Settings that matter most

| Variable | Effect [S:orfsdocs] | Use |
|---|---|---|
| `CORE_UTILIZATION` | core utilization in percent | start at 30 to 50; lower it for congestion |
| `PLACE_DENSITY` / `PLACE_DENSITY_LB_ADDON` | target density, or an addition to the computed lower bound | prefer the addon: it adapts to the design |
| `SYNTH_HIERARCHICAL` | keeps hierarchy; default is flat | for debug and per-module area |
| `ABC_AREA` | area script instead of the default speed script | when timing has slack |
| `SYNTH_MEMORY_MAX_BITS` | limit for memories built from flops | do not just raise it; see below |
| `SYNTH_MOCK_LARGE_MEMORIES` | shrinks large memories to one row | exploration only: the result is not the design |
| `ADDITIONAL_LEFS`, `ADDITIONAL_LIBS` | views of hard macros | with the GDS list for the final merge |
| `MACRO_PLACEMENT_TCL` | manual placement of some or all macros | when the automatic result is poor |
| `BLOCKS` | sub-blocks built as hard macros | [[physical/hierarchical-and-tiled-design]] |
| `SETUP_SLACK_MARGIN`, `HOLD_SLACK_MARGIN` | repair to more, or with a negative value less, than zero slack | small positive hold margin before routing |
| `TNS_END_PERCENT` | share of violating endpoints to repair; default 100 | lower only for quick trials |
| `ROUTING_LAYER_ADJUSTMENT` | reduces layer capacity seen by the global router | higher helps detailed routing and risks detours |
| `CELL_PAD_IN_SITES_GLOBAL_PLACEMENT` | space around cells | pin-access problems |
| `SKIP_CTS_REPAIR_TIMING` | skips timing repair after the clock tree | exploration only |
| `LEC_CHECK` | equivalence checks inside the flow, on when its tool is installed | confirm in the log that it RAN |

## Symptoms

| Symptom | First checks |
|---|---|
| Synthesis stops on memory size | a RAM became flops. Use a macro with its views, or a smaller memory: [[rtl/memories-and-sram]] |
| Module not found | file missing in `VERILOG_FILES`, or a macro without a blackbox model |
| Synthesis rejects SystemVerilog | the default reader supports a subset; choose another front end with `SYNTH_HDL_FRONTEND` [S:orfsdocs] |
| Cell count far too low | logic removed: output unconnected, clock or reset tied, wrong top. Read `synth_check.txt` |
| Floorplan: pins do not fit | die too small for the pin count; larger die or more pin layers |
| Placement: density error | utilization too high, or macros take the area; lower `CORE_UTILIZATION` |
| Global route: congestion | open the heat map, find WHERE: between macros, near pins, or everywhere. Then fix the floorplan, padding or utilization, in this order |
| Detailed route does not converge | local pin access or congestion; look at the layer and place of the violations; do not just add iterations |
| Setup fails after synthesis already | RTL or constraint problem; place and route will not repair it: [[debug/timing-debug]] |
| Hold repair adds very many buffers | clock skew or a wrong constraint (IO hold, missing clock group); fix it before repair |
| Timing good after placement, bad after routing | detours from congestion; compare the wire length of the path |
| Flow finished, no slack in the report | no clock matched: the port name in the SDC is wrong |

## Before you believe the result

1. The SDC clock is on a real port and the final report has the expected number of endpoints.
2. Setup and hold slack are at least zero, and no slew or capacitance violations remain.
3. `5_route_drc.rpt` is empty, and a separate DRC and LVS were run. The router's own check does not
   replace the DRC deck.
4. The final netlist is equivalent to the RTL.
5. No shrunk memories, no skipped repair, no empty macro GDS (`GDS_ALLOW_EMPTY` hides these
   [S:orfsdocs]).
6. Tool commits, platform, configuration and SDC are saved with the numbers.

## Comparing two runs

Change one variable. Small changes also move the result by chance: repeat with three or more seeds or
small changes of utilization, and call it an improvement only if the difference is larger than this
spread. The AutoTuner of ORFS can sweep any variable that can be set on the command line
[S:orfsdocs]. Include the clock period in the sweep, and judge by the period actually achieved
(`period - WNS`).

## Related pages

[[reference/open-source-flow]], [[flow/overview]], [[physical/floorplanning]],
[[physical/routing-and-si]], [[debug/physical-debug]], [[flow/agent-playbook]].
