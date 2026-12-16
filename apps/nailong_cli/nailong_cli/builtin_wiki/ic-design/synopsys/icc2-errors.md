# ICC2 and Fusion Compiler errors and warnings: library, placement, CTS and route problems

Messages appear with a family prefix and number, e.g. `Error: ... (PLACE-xxx)`. Families seen in
ICC2/Fusion logs include NDM (library data), DPUI (design/physical UI), PLACE/OPT (placement and
optimization), CTS, ZRT (the Zroute router), NEX (extraction), and UIC (user interface commands)
[R]. Specific numbers are not listed here because they were not confirmed in public sources;
use `man <ID>` in the shell for the explanation of the exact ID in your release and search this
wiki by the message text.

## Library and design setup

| Symptom | Cause | Fix |
|---|---|---|
| reference library not found / cannot open NDM | wrong path in `create_lib -ref_libs` | fix the path; check permission; use the flow kit's NDM |
| cell has no physical (frame) view | std cell or macro lacks FRAM in the NDM | use the correct NDM with frames; check library prep |
| `link_block` unresolved references | netlist cell missing from NDM or misnamed | match library; check Verilog names (hierarchy, escaped names) |
| technology file/layer map mismatch | wrong `.tf` or layer map | use the flow kit pair |
| no parasitic tech data (TLU+) for corner | `read_parasitic_tech` missing | provide the data per corner |
| scenario has no corner/mode | incomplete scenario | `create_scenario`, set mode/corner/constraints |

## Floorplan and power

| Symptom | Cause | Fix |
|---|---|---|
| macro placement overlaps or outside core | manual placement error, keepout/halo conflict | recheck coordinates; use `create_keepout_margin` |
| cannot place pins: no legal track positions | pin layers/spacing, pin constraints too tight | relax or check constraints |
| power connection missing (`connect_pg_net`) | PG connections unspecified for macros/standard cells | define PG nets and connect |
| `check_pg_drc` or connectivity errors | stripes/rails misaligned, missing vias, floating macros | fix the PG plan |

## Placement and optimization

| Symptom | Cause | Fix |
|---|---|---|
| placement cannot be legalized | too high utilization, blockages, regions, cell padding too large | lower utilization; remove or adjust blockages; check placement regions |
| congestion hotspots after placement | macro channels too narrow, pin density, high-utilization area | see [[physical/placement]] |
| scan chain definition missing or mismatched | scan DEF not loaded or not matching | load scan definition; see Innovus counterpart `IMPSP-9099` in [[cadence/innovus-errors]] |
| timing shows large violations after place | wrong or ideal constraints; missing scenario; big macro-driven paths | verify SDC and scenario status first |
| max transition/cap violations remain | long nets, weak drivers, wrong max limits | see [[physical/timing-closure]] |
| "no clocks found" in CTS | SDC without `create_clock` for the design's clocks | load constraints; same as Innovus `IMPCCOPT-4082` |

## CTS

| Symptom | Cause | Fix |
|---|---|---|
| CTS skips a sink or reports unbalanced tree | clock gating or mux in the path; exclude pins; generated clocks not defined | check `report_clock_tree`; define clocks; set CTS exceptions deliberately |
| huge skew/latency | unconstrained or unbalanced macros with long latency | set `set_clock_latency` or useful skew; use balancing options |
| NDR violations | route rules not supported on layers | adjust rule layers |

## Routing

| Symptom | Cause | Fix |
|---|---|---|
| shorts/opens after `route_auto` | congestion, blockages, pin access problems | run route optimization iterations; relieve congestion upstream |
| spacing/min-area/via violations | tech rule corner cases, ECO routes | run `route_opt`/ECO route repair; check specific rule names |
| antenna violations | long metal over gate with no diode | antenna fixing (diodes/jumpers) via route options |
| extraction mismatch with signoff | engine difference | use signoff extraction for signoff decisions |

## Generic

- Message limit reached hiding later messages: raise the limit when debugging (`set_message_info`
  options) [R].
- Crash/internal error: record the log and block save; re-run from the previous saved block; reduce
  to a repro.
- Multi-core/license issues are environment problems: [[flow/agent-playbook]].

## Related pages

[[synopsys/icc2-fusion-guide]], [[debug/physical-debug]], [[physical/routing-and-si]].
