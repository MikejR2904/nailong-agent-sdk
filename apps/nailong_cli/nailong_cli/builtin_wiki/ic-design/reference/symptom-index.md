# Symptom index: from what you see to the page that explains it

Find the symptom, open the page, then verify with the tool's own message help. Message IDs here are
those confirmed in public sources unless stated in the linked page.

## Simulation

| You see | Go to |
|---|---|
| `Error-[URMI] Unresolved modules` (VCS) | [[synopsys/vcs-errors]] |
| `Error-[ICPD_INIT] Illegal combination of drivers` | [[synopsys/vcs-errors]] |
| `*E,CUVMUR`, `*E,CUVHNF`, `*W,CUVWSI` (Xcelium) | [[cadence/xcelium-errors]] |
| `UVM_FATAL`/null virtual interface/test ends at time 0 | [[verification/uvm-guide]] |
| X on outputs, hang, race, mismatch only at gates | [[debug/simulation-debug]], [[verification/gate-level-simulation]] |
| coverage plateau, holes | [[verification/coverage-closure]] |
| assertion never fires, vacuous pass | [[verification/assertions-sva]] |
| formal proof undetermined, over-constrained | [[verification/formal-verification]] |
| everything passes but nobody knows what was tested | [[verification/proving-checks-can-fail]] |
| stream drops, repeats or reorders a beat; hang between two blocks | [[rtl/handshakes-and-interfaces]] |
| memory returns old data or X after a write | [[rtl/memories-and-sram]] |
| processor runs simple tests and fails with stalls or back-to-back dependencies | [[rtl/riscv-core-design]] |
| matrix result wrong or shifted, accumulator overflow | [[rtl/systolic-arrays]] |

## RTL quality

| You see | Go to |
|---|---|
| latch inferred, combinational loop | [[rtl/coding-guidelines]], [[synopsys/design-compiler-errors]] |
| `CDFG-360`, `CDFG-372`, `CDFG2G-622`, `VLOGPT-37` (Genus) | [[cadence/genus-errors]] |
| CDC violations, metastability, reset crossing | [[rtl/clock-reset-cdc]] |
| lint waiver questions | [[rtl/lint-and-static-checks]] |
| clock gating, power domains, isolation | [[rtl/low-power-rtl]], [[physical/low-power-implementation]] |

## Synthesis

| You see | Go to |
|---|---|
| `LINK-5` unresolved reference, `UID-341` | [[synopsys/design-compiler-errors]] |
| `UID-58` cannot read db, `UID-993` driving cell | [[synopsys/design-compiler-errors]] |
| `ELABUTL-124`, `CDFG-508`, `GLO-32` | [[cadence/genus-errors]] |
| `LBR-436`, library warnings | [[cadence/genus-errors]] |
| negative slack after synthesis | [[synthesis/optimization-playbook]], [[debug/timing-debug]] |
| unconstrained endpoints, no clocks | [[synthesis/constraints-sdc]] |
| memory became thousands of flops | [[rtl/memories-and-sram]] |
| netlist has `assign`, bad names | [[synthesis/synthesis-guide]] |
| equivalence check fails | [[synthesis/netlist-verification]], [[synopsys/formality-guide]], [[cadence/conformal-guide]] |
| scan chain DRC, low test coverage | [[dft/scan-and-atpg]] |

## Physical design

| You see | Go to |
|---|---|
| `IMPVL-209`, `IMPVL-902`, `IMPVL-375` (Innovus netlist read) | [[cadence/innovus-errors]] |
| `IMPSYC-2` library import | [[cadence/innovus-errors]] |
| `IMPSP-9099` scan chains not defined | [[cadence/innovus-errors]], [[dft/scan-and-atpg]] |
| `IMPCCOPT-4082` no timing clocks | [[cadence/innovus-errors]], [[physical/clock-tree-synthesis]] |
| `IMPOPT-7118` I/O error | [[cadence/innovus-errors]] (environment) |
| congestion hotspots | [[physical/placement]] |
| macro placement, power grid sizing | [[physical/floorplanning]] |
| skew, hold explosion after CTS | [[physical/clock-tree-synthesis]] |
| DRC shorts/antenna after route | [[physical/routing-and-si]] |
| IR drop, EM, LVS fail | [[physical/power-integrity-and-signoff]] |
| setup/hold fixing procedure | [[physical/timing-closure]] |

## Timing analysis

| You see | Go to |
|---|---|
| unconstrained endpoints (`check_timing`) | [[synopsys/primetime-guide]], [[synthesis/constraints-sdc]] |
| timing differs between tools | [[synopsys/primetime-errors]], [[debug/timing-debug]] |
| hold/recovery/removal/min pulse | [[debug/timing-debug]] |

## Environment

license failure, command not found, permission denied, disk full: do not edit the design;
[[flow/agent-playbook]].

## Unknown message

`man <ID>` (Innovus [V], DC/PT/ICC2 [R]), `xmhelp <tool> <code>` (Xcelium [V]); search this wiki
for the ID and the message text; read [[start-here]].
