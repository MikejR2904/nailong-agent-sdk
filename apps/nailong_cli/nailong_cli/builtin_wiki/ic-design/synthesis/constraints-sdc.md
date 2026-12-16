# Timing constraints (SDC): clocks, I/O, exceptions, modes, and how to check them

The SDC (Synopsys Design Constraints, Tcl) tells every tool what timing the design must meet. Wrong
constraints produce wrong silicon with a clean report. Treat the SDC as a design document: reviewed,
version controlled, and identical in meaning across synthesis, place and route and signoff.

## Core commands

```tcl
create_clock -name clk -period 1.0 -waveform {0 0.5} [get_ports clk]
set_clock_uncertainty -setup 0.08 [get_clocks clk]
set_clock_uncertainty -hold  0.03 [get_clocks clk]
set_clock_latency 0.3 [get_clocks clk]              ;# ideal clock only, pre-CTS
set_clock_transition 0.08 [get_clocks clk]          ;# ideal clock only
create_generated_clock -name clk_div2 -source [get_ports clk] -divide_by 2 [get_pins u_div/q]
set_input_delay  -clock clk -max 0.30 [get_ports din*]
set_input_delay  -clock clk -min 0.05 [get_ports din*]
set_output_delay -clock clk -max 0.25 [get_ports dout*]
set_driving_cell -lib_cell BUF_X2 [get_ports din*]
set_load 0.02 [get_ports dout*]
set_false_path -from [get_clocks clk_a] -to [get_clocks clk_b]
set_multicycle_path 2 -setup -from [get_pins a/q] -to [get_pins b/d]
set_multicycle_path 1 -hold  -from [get_pins a/q] -to [get_pins b/d]
set_clock_groups -asynchronous -group {clk_a} -group {clk_b}
set_case_analysis 0 [get_ports test_mode]
set_max_transition 0.2 [current_design]
set_max_fanout 20 [current_design]
```

## Clocks

- Every clock source (port or internal PLL output) needs `create_clock`; every divided/gated/muxed
  clock derived from a flop output needs `create_generated_clock`, pointing at its master. A clock
  not defined means its registers are unconstrained (no setup check).
- Uncertainty models jitter and skew margin: pre-CTS include estimated skew plus jitter; post-CTS
  with propagated clocks use jitter only, plus a small margin.
- Ideal clocks (pre-CTS) use `set_clock_latency` and `set_clock_transition`; after CTS use
  `set_propagated_clock [all_clocks]` and remove ideal latencies.
- Multiple frequency modes: define each in its own mode (SDC set), do not combine contradictory
  clocks in one.

## I/O constraints

- Input delay is the external logic's delay plus its clock offset: arrival at the port relative to the
  clock; output delay is the downstream setup requirement. Use realistic numbers from the interface
  spec or the neighbouring block's budget (see hierarchical budgeting).
- A port without input delay is unconstrained: its paths are not checked. A combinational path from
  input to output needs both delays against a common clock (a virtual clock if the port clocks differ).
- Driving cell and load make transitions realistic. Missing them makes I/O paths optimistic.

## Exceptions

| Exception | Valid use | Wrong use |
|---|---|---|
| `set_false_path` | the path can never be sensitized or is not timed (static configuration, asynchronous crossing handled by synchronizer plus max-delay) | hiding a failing real path |
| `set_multicycle_path` | the data is intentionally captured N cycles later (with matching enable logic) | to hide slow logic: it needs the hold counterpart and RTL that guarantees it |
| `set_clock_groups -asynchronous` | no timing relation between the clocks | for clocks that are actually synchronous |
| `set_disable_timing` | breaks combinational loops that are intentionally non-functional | to remove a real path |
| `set_case_analysis` | fixed modes (test mode off, configuration constant) | when the mode actually toggles |
| `set_max_delay -datapath_only` | bound the delay of an async crossing | no bound at all; also useless if a false-path-like exception (including `set_clock_groups -asynchronous` without an allow-paths option) covers the same paths and takes precedence [R] |

Rules: each exception names the exact objects (not `*` wildcards), has a comment with the reason, and
is reviewed with the RTL owner. For multicycle setup N, hold usually needs `N-1`. Check: after each
exception, run `report_exceptions` and `report_analysis_coverage`.

## Hierarchy and modes

- Block-level SDC comes from top-level budgets: boundary I/O delays represent the neighbours.
  Re-derive after any RTL change in interface timing.
- Modes: functional, scan shift, scan capture, test modes (`set_case_analysis` to select). Each mode
  is timed in its own scenario.

## Checking constraints

```tcl
check_timing -verbose
report_clock -skew
report_port -verbose
report_exceptions
report_analysis_coverage     ;# PrimeTime/Tempus: how much is actually checked
```

- No unconstrained endpoints; no clocks missing; no unexpected clock-domain paths.
- Compare the endpoint list of all registers with those that have a check; every register must be
  timed by exactly one clock, unless justified.
- Run constraint quality checks in static tools (SpyGlass constraints goal) before synthesis.

## Over-constraining and under-constraining

- Under-constrained (missing delays, false paths too broad): silicon failures. Costly and invisible.
- Over-constrained (uncertainty too large, input delays too tight): wasted area and power,
  failed convergence. Use realistic numbers and increase margin only where the flow needs it.

## Related pages

[[synthesis/synthesis-guide]], [[synopsys/primetime-guide]], [[debug/timing-debug]], [[rtl/clock-reset-cdc]].

Confidence tag `[R]` (recalled, confirm with the tool) is explained in [[start-here]].
