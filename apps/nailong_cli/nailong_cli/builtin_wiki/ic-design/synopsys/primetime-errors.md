# PrimeTime warnings and errors: constraint, link, parasitic and analysis-coverage problems

PrimeTime messages carry IDs in parentheses (families such as LNK, UITE, PTE, RC, PARA, DMM
appear in logs [R]). Specific numbers are not listed here because they were not confirmed in a
public source; read the message text, then `man <ID>` at the `pt_shell` prompt [R] for the
explanation of the exact ID in your release. This page describes the problems by symptom and text.

## Link and library

| Symptom text (paraphrased) | Cause | Fix |
|---|---|---|
| unresolved reference / cannot find design or lib cell during `link_design` | netlist cell not in `link_path`; macro library missing; wrong corner library | add the library; check names |
| library cell has no timing arcs, or missing `.lib` data for a macro | macro model incomplete | use the correct macro timing model (.lib/.db) |
| `Warning: cannot find library ...` | `link_path` entry wrong | fix the path |
| units differ between libraries | mixed units in libraries | check library time/capacitance units; tools usually reconcile but report |

## Constraints (read_sdc / source)

| Symptom text | Cause | Fix |
|---|---|---|
| `Can't find ... in design` for ports/pins/cells/clocks | SDC name does not exist in this netlist (hierarchy changed, flattened names, typo) | rebuild SDC for this netlist or fix names; check with `get_*` |
| clock not defined / no clock reaches register | missing `create_clock`, or clock net broken by an unconnected port | define the clock on the correct pin; `report_clock` |
| `generated clock ... master not found` | wrong `-source` pin | point `-source` to the master clock pin |
| `set_input_delay` on a clock port or with no clock | missing `-clock` | fix |
| conflicting exceptions (false path overrides multicycle) | priority rules | check `report_exceptions`; remove the wrong one |
| `set_case_analysis` makes the design inactive | constants kill the path | verify the mode |

## `check_timing` findings

| Check name | Means | Fix |
|---|---|---|
| unconstrained_endpoints | endpoints with no timing check | add clocks / I/O delays; verify the clock reaches the cell |
| no_clock | a register clock pin has no clock | define or connect the clock |
| no_input_delay / no_output_delay | ports with no external timing | add I/O delays |
| generated_clocks | a generated clock is not reached by its master | fix `create_generated_clock` |
| loops | combinational loops in the timing graph | remove or break with reason |
| multiple_clock | a pin is driven by more than one clock | use clock groups or logic exclusive constraints |
| partial_input_delay | only min or only max delay specified | specify both |
| data_check/clock gating | gating or data checks missing a clock | define |

## Parasitics

| Symptom | Cause | Fix |
|---|---|---|
| `Warning: parasitic file ... nets not found` / low annotation percent | netlist names do not match SPEF (different hierarchy, flattened names) | extract from the same netlist; match hierarchy delimiter |
| mismatch RC corner vs library corner | wrong pairing | use the foundry's corner pairing |
| `report_annotated_parasitics` shows many unannotated nets | partial SPEF, missing macro | extract again; check the macro interface |
| zero-wire-load timing too optimistic | parasitics not read | read SPEF |

## Analysis coverage

`report_analysis_coverage` lists which checks were done for what share of constrained endpoints:
setup, hold, recovery, removal, min pulse width, clock gating. A low coverage number or "untested"
count means the report hides unchecked paths; fix constraints or library arcs before signing off.

## Crashes, memory and performance

- Memory: very large designs may need more RAM or hierarchical STA; reduce reports.
- Run time: do not run `report_timing -max_paths` with huge limits on every endpoint.
- PBA slowness: restrict to the failing endpoints.

## When timing disagrees with another tool

Before blaming the other tool, compare: same libraries and corners, same SDC, same parasitics, same
derate and CRPR settings, same clock propagation mode, same SI setting. The vast majority of
differences come from one of these, not from the engines.

## Related pages

[[synopsys/primetime-guide]], [[debug/timing-debug]], [[synthesis/constraints-sdc]].
