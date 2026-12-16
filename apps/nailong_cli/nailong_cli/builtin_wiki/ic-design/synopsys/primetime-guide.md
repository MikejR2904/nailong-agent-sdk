# Synopsys PrimeTime guide: STA setup, constraints, checks, reports, derating, ECO and power

PrimeTime (`pt_shell`) is the signoff static timing analyzer. It reads the netlist, libraries,
constraints and extracted parasitics, and reports setup, hold, recovery/removal, pulse width, max
transition, max capacitance and clock-gating checks for all paths without simulation. Commands are
common usage; confirm options with `man <command>` [R].

## 1. Setup and read

```tcl
set_app_var search_path "./libs"
set_app_var link_path   "* ss_0p72v_125c.db ff_0p88v_m40c.db sram_ss.db"
read_verilog top.v
current_design top
link_design
read_parasitics -format spef top.spef.gz
read_sdc top.sdc                       ;# or source constraints
set_propagated_clock [all_clocks]      ;# after CTS; before CTS clocks are ideal
update_timing
```

- Use the library corner (PVT) that matches the analysis; one run per corner and mode, or the
  multi-scenario flow (distributed multi-scenario analysis, DMSA) for MCMM [R].
- `link_design` errors mean the same as in Design Compiler: unresolved references, wrong link
  path.
- Before CTS clocks are ideal (no tree latency); after CTS use propagated clocks and the real tree.
- Read the parasitics for the same corner (RC corner: cworst, cbest, rcworst, rcbest) as the
  library corner. Mismatched corner pairs invalidate the analysis.

## 2. Constraints sanity (do this before reading numbers)

```tcl
check_timing -verbose
report_clock -skew -attribute
report_analysis_coverage
report_exceptions
report_case_analysis
report_disable_timing
```

`check_timing` findings (names vary by version) [R]: `no_clock` (a register without a clock),
`unconstrained_endpoints`, `no_input_delay`, `generated_clocks` (a generated clock's master
undefined), `loops`, `multiple_clock` (a pin reached by more than one clock), `partial_input_delay`.
An unconstrained endpoint has no setup check because the tool cannot compute one (no clock
reaching the endpoint, a missing library timing check, or a blocked path); fix the constraint, do
not ignore the warning. See [[synthesis/constraints-sdc]].

## 3. Reports

| Command | Purpose |
|---|---|
| `report_timing -delay_type max -path_type full_clock_expanded -max_paths 10 -nworst 1 -slack_lesser_than 0` | worst setup paths with clocks |
| `report_timing -delay_type min ...` | hold |
| `report_timing -from X -through Y -to Z` | specific path |
| `report_timing -nets -capacitance -transition_time -input_pins -crosstalk_delta` | add detail per stage |
| `report_constraint -all_violators -max_delay -min_delay -max_transition -max_capacitance` | all violating checks |
| `report_global_timing` | WNS/TNS per path group summary |
| `report_qor` | summary numbers |
| `report_clock_timing -type skew` | skew per clock |
| `report_noise` / `report_si_bottleneck` | SI [R] |
| `report_clock_gating_check`, `report_min_pulse_width` | clock-related checks |
| `report_analysis_coverage` | which checks were performed and on what share of endpoints |

## 4. Reading a path report

Startpoint -> endpoint; the data path (launch clock arrival + clock-to-Q + logic + wire) against the
required time (capture clock edge + clock path - setup - uncertainty). Look at: the number of
cells, big delays and big fanout stages, large transition, crosstalk delta, clock path skew and
CRPR, the derate, the clock uncertainty and the margin: see [[debug/timing-debug]].

## 5. Variation and pessimism

- OCV: derate launch late and capture early for setup (`set_timing_derate`). AOCV (depth/distance
  tables, `read_aocvm`, `timing_aocvm_enable_analysis true`) and POCV/LVF (statistical, `read_ocvm`
  or library-supplied LVF tables, `timing_pocvm_enable_analysis true`) reduce pessimism [R].
- CRPR (clock reconvergence pessimism removal): `set_app_var timing_remove_clock_reconvergence_
  pessimism true`. Without it, setup and hold have extra pessimism on the common clock path.
- SI crosstalk: `set_app_var si_enable_analysis true`; read coupling-capacitance SPEF. Delta delays
  add to setup and hold; noise analysis checks glitch.
- Path-based analysis (PBA): `-pba_mode path` (or `exhaustive`) removes graph-based pessimism for
  the worst endpoints; slower. Use on the failing set.
- Clock gating, latch time borrowing, min pulse width, recovery/removal checks are all reported
  in the standard flow.

## 6. ECO and fixing

- `fix_eco_timing -type setup|hold`, `fix_eco_drc -type max_transition|max_capacitance|noise` write
  netlist changes (sizing, buffering, Vt swapping, clone), `write_changes -format icctcl|innovus` outputs the
  ECO script for the physical tool [R]. See [[physical/timing-closure]].
- Hold fixes add delay (buffers) on short paths without breaking setup: check the same paths in the
  setup corner afterward.

## 7. Power (PrimePower mode)

- `read_vcd` / `read_saif` (activity from simulation), `set_power_analysis_options`, `update_power`,
  `report_power -hierarchy`. Accuracy comes from realistic activity and extracted parasitics;
  vectorless propagation is rough. See [[rtl/low-power-rtl]].

## 8. Practical rules

- Run signoff from a script with fixed tool version, libraries and parasitics; save the report set.
- Make the signoff constraint set identical to the implementation set (same modes/corners); changes
  are tracked.
- Zero unconstrained endpoints and a reviewed exceptions list before trusting WNS.
- Compare the synthesis tool's timing with PrimeTime early: large differences mean a constraint or
  parasitic mismatch, not an optimization problem.

## Related pages

[[synopsys/primetime-errors]], [[debug/timing-debug]], [[physical/timing-closure]],
[[physical/power-integrity-and-signoff]], [[cadence/tempus-voltus-quantus-guide]] (Tempus equivalent).

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
