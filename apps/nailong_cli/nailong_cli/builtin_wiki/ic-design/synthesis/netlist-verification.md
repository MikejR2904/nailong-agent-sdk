# Verifying a synthesized netlist: equivalence checking, gate-level simulation, STA and structural checks

A netlist can be wrong in ways the tools do not announce: removed logic, wrong constants, merged
registers, scan wiring, X behaviour. Verify every netlist handoff with several independent checks.

## Check set (in order of cost)

| # | Check | Finds | Tools |
|---|---|---|---|
| 1 | Reader/log sanity | unresolved refs, errors, dropped files | synthesis log |
| 2 | Structural netlist checks | unconnected ports, multi drivers, loops, ties, naming, `assign` | `check_design`, lint on netlist |
| 3 | Constraint consistency | SDC applies to this netlist, no object missing | `check_timing`, `report_analysis_coverage` |
| 4 | Equivalence checking RTL vs netlist | any function difference at compare points | Formality, Conformal |
| 5 | STA | timing in all modes and corners | PrimeTime, Tempus |
| 6 | Gate-level simulation | reset, X, init, clock gating, timing checks | VCS, Xcelium |
| 7 | Power-structure checks | isolation, retention, level shifter structures | VC LP, Conformal LP |

## Equivalence checking (LEC)

- Run RTL (golden) vs synthesized netlist (revised) with the synthesis tool's mapping information:
  SVF for Formality ([[synopsys/formality-guide]]), `write_do_lec` information for Conformal
  ([[cadence/conformal-guide]]).
- Expected setup: scan enable and test mode constants, same black boxes, same memory models,
  clock gating information.
- Required outcome: all compare points equivalent, with zero unexplained unmapped, non-compared or
  aborted points. A "pass" with unmapped registers is not a pass.
- Re-run at each later netlist: after DFT insertion, after place-and-route (netlist from the
  physical tool), and after each ECO (previous netlist as golden).

## Triage of failing points (summary; details in the tool pages)

1. Setup first: missing SVF/mapping information, wrong constants (scan enable), black-box mismatch,
   different parameter or define values between sides, version mismatch of the verification file.
2. Pattern: many failing points sharing one cause (one unmapped register feeding a cone) -> fix
   the cause.
3. Real differences: examine the counterexample and the cone; compare to the RTL; decide whether
   the RTL or the netlist is wrong (the netlist can also be right if the RTL relies on X-optimism).
4. Known transformation: retiming, state re-encoding, register merging need the matching
   information or a sequential equivalence flow.

## Gate-level simulation

See [[verification/gate-level-simulation]]. Minimum: reset and basic operation, scan shift (if DFT),
clock gating, one low-power sequence, with zero-delay first, then SDF.

## Static timing and constraints

- Use PrimeTime/Tempus with the written SDC and netlist (not the original) to confirm the
  synthesis tool's timing. Disagreement points to a constraint application difference.
- `check_timing` zero unconstrained endpoints on the netlist.

## What to record

Tool versions, input checksums (RTL commit, library names, SDC), command log, result summaries
(equivalent points count, unmapped count), list of constants and waivers used. Without them the
result is not reproducible and not reviewable.

## Related pages

[[synthesis/synthesis-guide]], [[debug/synthesis-debug]], [[verification/formal-verification]],
[[flow/checklists]].
