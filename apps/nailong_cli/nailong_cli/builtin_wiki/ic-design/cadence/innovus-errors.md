# Innovus messages: IMPVL, IMPSP, IMPCCOPT, IMPSYC, IMPOPT, IMPLF, NRIG and how to resolve them

Innovus messages print as `**ERROR: (IMPVL-209): text` or `**WARN: (IMPSP-9099): text`. The prefix
names the subsystem: IMPVL (Verilog netlist reader), IMPLF (LEF reader), IMPSYC (system/library
import), IMPSP (special routing and placement checks), IMPOPT (optimization), IMPCCOPT (clock tree
synthesis), NRIG/NRDB/NRDR (NanoRoute) [R]. Look up any ID: `man IMPVL-209` prints the explanation
[V]. Confidence tags: `[V]` confirmed in a public source; `[R]` recalled.

## Netlist and library import

| ID | Message gist | Tag | Cause and fix |
|---|---|---|---|
| IMPVL-209 | syntax error in the netlist at a stated line | V | `man IMPVL-209` shows the location; fix the Verilog text (a netlist from another tool may use constructs the reader rejects, escaped names, `assign`) |
| IMPVL-902 | failed to read the netlist | V | follows a syntax error like IMPVL-209; fix the first one |
| IMPVL-375 | a keyword is not supported by the Verilog reader | V | the netlist uses unsupported SystemVerilog or constructs; write a plain structural netlist (the synthesis tool's netlist writer) |
| IMPSYC-2 | cannot import a timing library | V | the `.lib` path is wrong, the file is corrupt, the library is not compatible; check the MMMC library sets |
| IMPLF-xxx | LEF reader errors: layer, site, macro or pin definitions invalid or duplicated | R | check the LEF order (technology LEF first), duplicate macros, units |
| unresolved cell/module | netlist references a cell absent from LEF or lib | R | add the missing LEF/lib; names must match case |

## Floorplan and placement

| ID | Message gist | Tag | Cause and fix |
|---|---|---|---|
| IMPSP-9099 | scan chains exist in the design but are not defined for N flops | V | scan DEF not read or incomplete before placement; load the scan definition or disable scan reorder; placement and timing quality can be hurt |
| placement checks (`check_place`) | cells off row/site, overlaps, unplaced instances | R | legalize (`refine_place`), remove conflicting blockages, lower utilization |
| `IMPSP-...` special route problems | power rails/stripes not connecting, floating macros | R | rerun `route_special`; check PG connections (`connect_global_net`) |

## Optimization

| ID | Message gist | Tag | Cause and fix |
|---|---|---|---|
| IMPOPT-7118 | failed to save a hold timer due to an I/O error | V | disk full, permission problem or a path that does not exist: an environment problem; free space or fix the path; rerun the step |
| IMPOPT warnings about cells `dont_touch` or `dont_use` blocking fixes | R | constraints applied earlier prevent buffering or sizing | review `dont_use` lists and `dont_touch` objects |
| timing not improving in `opt_design` | R | constraint or clock issue, not an optimization limit | see [[physical/timing-closure]], check ideal vs propagated clocks, check the analysis views |

## Clock tree

| ID | Message gist | Tag | Cause and fix |
|---|---|---|---|
| IMPCCOPT-4082 | no timing clocks found, so clock trees cannot be extracted; an SDC file should be loaded | V | the SDC has no `create_clock` for the clocks, or the SDC was not read in the analysis views; fix constraints and the MMMC mode |
| CCOpt skew group warnings | R | sinks with different clock arrival expectations, generated clocks undefined, exceptions | review `report_ccopt_skew_groups`, define generated clocks |

## Routing

| ID | Message gist | Tag | Cause and fix |
|---|---|---|---|
| NanoRoute `NRIG`/`NRDB` messages | R | non-default rule problems, via definitions, pin access | `man <ID>`; check LEF via rules and the NDR |
| `verify_drc` violations | R | short, spacing, min area, via, antenna | see [[physical/routing-and-si]] |
| open nets after route | R | congestion, blockage, pin access | rerun with search-and-repair; relieve congestion upstream |

## Procedure

1. Find the first `**ERROR`. For import errors the later ones are fallout.
2. `man <ID>` to read the explanation.
3. Check the source file and line the message gives; for files, do not edit foundry data: fix your
   input.
4. If the message is a warning that repeats thousands of times, count the IDs and decide if the
   total is acceptable.
5. For crashes (`Segmentation fault`, `internal error`): save the log and the last good database;
   restart from there with a reduced step.

## Related pages

[[cadence/innovus-guide]], [[debug/physical-debug]], [[synopsys/icc2-errors]].
