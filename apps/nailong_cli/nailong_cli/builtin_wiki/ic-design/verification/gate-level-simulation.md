# Gate-level simulation (GLS): netlist, SDF, X handling, timing checks and debug

GLS simulates the synthesized or routed netlist with library cell models, optionally with
back-annotated delays (SDF). It checks things RTL simulation and static checks do not show well:
reset and initialization of real flops, X behaviour, scan and low-power structures, clock gating
and glitch behaviour, and equivalence of the test environment with the implementation. It is slow:
use selected tests, not the whole regression.

## Variants

| Mode | Delays | Use |
|---|---|---|
| Zero-delay GLS | none (unit/zero) | functional check of the netlist, early after synthesis |
| Unit-delay | 1 per cell | races exposed; rarely used |
| SDF back-annotated (min, typ, max) | from the implementation | timing checks and real behaviour; slow |

## Setting it up

1. Netlist: no unresolved references; library simulation models for every cell (Verilog models
   from the library vendor), plus the macro models.
2. SDF: from synthesis or from layout (`write_sdf` in PrimeTime/Tempus, DC `write_sdf`, Innovus
   `write_sdf`), matching the netlist exactly (same names, same hierarchy). Choose corner
   (min/typ/max) intentionally: setup problems appear with max delays, hold with min.
3. Annotate: `$sdf_annotate("design.sdf", tb.dut, , "sdf.log", "MAXIMUM")` or the simulator
   command-line option; read the annotation log. Check the annotated percentage and the count of
   unmatched instances; a low percentage means the SDF does not match the netlist.
4. Timing checks in the library models (`specify` blocks with `$setup`, `$hold`, `$width`) are
   enabled by default; they generate violation messages and set an X into a flop through a
   notifier register.
5. Compile flags: VCS `+neg_tchk +sdfverbose -negdelay` for negative timing check support, `+delay_mode_unit`
   for unit delay, `+notimingcheck` to disable checks, `+nospecify` to strip specify blocks (zero
   delay functional) [R]. Xcelium: `-sdf_file`, `-sdf_verbose`, `-notimingchecks`, `-delay_mode zero|unit|path` [R].

## Typical problems and causes

| Symptom | Cause | Action |
|---|---|---|
| X on outputs after reset | flops not reset by the testbench sequence, or reset too short for the netlist, or X-pessimism from gate-level mux/latch structures | extend reset; check the reset reaches all flops; use power-up initialization of selected nets only with approval |
| Setup/hold timing violation messages at time 0 or around reset | asynchronous inputs from the testbench changing near the clock edge | align testbench stimuli with the clock edge delay model; drive inputs after the active edge with a small delay |
| Hold violations on scan or inter-clock paths | testbench input skew vs clock tree latency | delay inputs by the tree latency; or exclude input timing checks on boundary flops |
| Mismatch vs RTL, small time shifts | gate delays shift when outputs change | compare at sampled times with tolerance; compare protocol-level, not cycle-by-cycle exact if delays are annotated |
| Mismatch after reset but only in GLS | RTL uses X-optimism (`if (x)` takes else) hiding a missing reset, while gates pessimistic | fix reset coverage in RTL |
| Large number of X after power-up | uninitialized memories, flops without reset | initialize memory models; model reset values; check that RTL does not rely on initial values |
| SDF annotation 0 percent | hierarchy name mismatch (testbench instance path) or flattened names | fix `$sdf_annotate` scope; regenerate with the same naming rules |
| Simulation extremely slow | full SDF with large design, waveform dump on all signals | reduce the test; dump only needed scopes; use a cycle-accurate short scenario |
| Negative timing check ignored | tool flags missing | enable negative timing check support |

## X-pessimism and X-optimism

- X-optimism: RTL `if (a)` with `a = X` takes the else branch, hiding an X. Hence RTL simulation
  "works" while the gate netlist with a mux propagates X. Fix by making RTL reset complete and by
  using X-propagation checks in RTL (formal X-prop, simulator X-prop modes).
- X-pessimism: gate-level propagation of X where the real hardware has a defined value (for
  example a flop with unknown value feeding a reconvergent mux). Resolve by initializing state
  properly, or in a controlled way for specific nets in simulation (`$deposit`), not by turning
  off checking globally.

## What to run

- A small set of smoke tests: reset, basic transactions, one scan shift test, one low-power
  sequence, one clock-gating test.
- At signoff: the agreed vectors, with SDF max and min, zero timing violations that are not
  explained and waived.
- After ECO: re-run a subset with the new netlist and SDF.

## Debugging a GLS failure

1. Reproduce the same test at RTL: does it pass? If yes the difference is in the netlist or timing.
2. Run zero-delay GLS: functional netlist issue (X, reset) vs timing issue (SDF).
3. Find the first X or first mismatch in time; trace it back through drivers in the waveform
   (see [[debug/simulation-debug]]); the cause is often the reset or a clock gate.
4. For a timing check violation: read the instance, the violated check, the arrival and required
   times, and compare with STA (the same path should be a violation or a documented false path).
5. If STA says the path is clean and GLS says violated, the testbench stimuli or SDF mismatch is
   the usual cause.

## Related pages

[[synthesis/netlist-verification]], [[verification/strategy]], [[debug/timing-debug]],
[[synopsys/vcs-guide]], [[cadence/xcelium-guide]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
