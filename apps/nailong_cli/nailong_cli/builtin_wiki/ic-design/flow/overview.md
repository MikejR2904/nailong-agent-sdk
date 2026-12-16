# IC design flow overview: stages, artifacts, handoffs and exit criteria

The digital flow turns a specification into manufacturable layout. Each stage consumes artifacts
from the one before, checks them, and hands on a smaller set. Most late schedule slips come from a
defect that was cheap to find at an earlier stage. Find each class of bug at the earliest stage
that can see it.

## Stages at a glance

| # | Stage | Main inputs | Main outputs | Synopsys | Cadence |
|---|---|---|---|---|---|
| 1 | Specification and architecture | requirements | block diagram, interface spec, clock/reset/power plan, PPA targets | - | - |
| 2 | RTL design | spec | RTL (Verilog/SV), file lists | - | - |
| 3 | Static RTL checks | RTL | lint, CDC, reset-domain, power-intent reports | SpyGlass | HAL, Conformal CDC |
| 4 | Functional verification | RTL, testbench | pass/fail, coverage, assertions | VCS, Verdi, VC Formal | Xcelium, Indago, JasperGold |
| 5 | Logic synthesis | RTL, libs, SDC, UPF | gate netlist, SDC, reports | Design Compiler, Fusion Compiler | Genus |
| 6 | DFT insertion | netlist | scan netlist, test protocol | DFT Compiler / TestMAX | Genus DFT, Modus |
| 7 | Netlist verification | RTL, netlist | equivalence result, gate-level sim | Formality, VCS | Conformal, Xcelium |
| 8 | Pre-layout timing | netlist, SDC | slack reports | PrimeTime | Tempus |
| 9 | Floorplan and power plan | netlist, LEF/NDM, SDC | floorplan, macro placement, power grid | ICC2, Fusion Compiler | Innovus |
| 10 | Placement | floorplan | placed design, optimized | ICC2 `place_opt` | Innovus `place_opt_design` |
| 11 | Clock tree synthesis | placed design | clocks built and balanced | `clock_opt` | `ccopt_design` |
| 12 | Routing | CTS design | routed design | `route_auto`, `route_opt` | `route_design`, NanoRoute |
| 13 | Signoff | routed design | STA, SI, power, EM/IR, DRC, LVS, antenna | PrimeTime, StarRC, IC Validator, RedHawk | Tempus, Quantus, Voltus, Pegasus |
| 14 | Tapeout | clean signoff | GDSII/OASIS, reports | - | - |

Tool names are the commonly used ones; sites mix vendors (for example Cadence synthesis with
Synopsys signoff). The flow concepts are the same.

## What each handoff must carry

- RTL to synthesis: clean RTL (lint clean, no latches by accident, CDC reviewed), one file list in
  compile order, parameters fixed, a constraint file (SDC) and, if used, power intent (UPF).
- Synthesis to physical: a netlist with no unresolved references and no `assign` statements on
  ports, the SDC that synthesis used (written back out, not the input), scan chain definitions,
  the same libraries (names and versions) physical design will load.
- Physical to signoff: a routed database, extracted parasitics (SPEF) from the foundry-approved
  extraction, the same SDC modes and corners as the signoff plan, and the ECO history.

## Where bugs are found cheaply

- Functional bug in RTL: simulation and formal at stage 4. At gate level (stage 7) it is 10x more
  expensive to understand, after layout 100x.
- Missing constraint or wrong clock: constraint checks (`check_timing`, `check_design`) at stage 5
  and 8. If found after routing, the whole back end reruns.
- Unsynthesizable or simulation/synthesis mismatching RTL: lint and a gate-level or equivalence
  check at stage 7.
- Clock-domain crossing and reset bugs: static CDC at stage 3. They do not show up reliably in
  simulation.
- Physical problems (congestion, IR drop) are cheapest to see at floorplan time with early
  estimates, see [[physical/floorplanning]].

## The loop inside every stage

1. Run with a recorded command, tool version, input checksums and seed.
2. Read the log from the top: first error, then warnings grouped by message ID (count them).
3. Check the stage's own sanity reports before QoR (see [[flow/checklists]]).
4. Only when it is sane, look at quality of results: timing, area, power, congestion.
5. Change one variable at a time; keep the previous result to compare.

## Typical turnaround and iteration shape

Front-end loops (edit, simulate) take minutes. Synthesis takes minutes to hours. Place and route
takes hours to days per iteration on a large block, so the physical stages are planned around few,
well-prepared iterations: freeze constraints and the floorplan as early as possible, use early
estimates, and fix with ECOs late instead of rerunning the flow. See [[physical/timing-closure]].

## Signoff in one paragraph

Signoff proves the layout meets timing at all required corners and modes (setup and hold, with
on-chip-variation derating and crosstalk), meets power and electromigration limits, has no design
rule violations (DRC), matches the netlist (LVS), has no antenna or density problems, and is still
logically equivalent to the RTL after all ECOs. Each is a separate tool run with its own signoff
rule set from the foundry. See [[physical/power-integrity-and-signoff]].

## Related pages

[[flow/agent-playbook]], [[flow/checklists]], [[rtl/coding-guidelines]], [[verification/strategy]],
[[synthesis/synthesis-guide]], [[physical/placement]], [[reference/glossary]].
