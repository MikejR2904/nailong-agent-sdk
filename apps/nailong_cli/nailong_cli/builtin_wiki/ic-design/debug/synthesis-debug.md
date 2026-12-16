# Synthesis debug playbook: failures, surprises in the netlist, QoR gaps and mismatches

## Failure to complete

| Symptom | Likely cause | Action |
|---|---|---|
| tool does not start | environment, license | [[flow/agent-playbook]] |
| library read errors | path/permission/format | fix path; check the library file size and header |
| parse errors | RTL syntax, SystemVerilog unsupported in this tool version, missing `-sv` | fix file order, package first, enable SV |
| unresolved references | file missing in list; macro lib missing | see [[synopsys/design-compiler-errors]] / [[cadence/genus-errors]] |
| elaboration fails on parameters | wrong parameter names/values | check `-parameters` / `elaborate` options |
| out of memory/long runtime | huge flat design, big arrays | hierarchical flow, reduce memory arrays to macros |

## Netlist surprises

- Registers disappeared: tool removed unused logic: compare with RTL flop count; the removed list
  (Genus `CDFG-508`, `GLO-32`, `GLO-34`) tells which [V]. Cause is usually an unconnected output
  or a constant enable.
- Latches appeared: elaboration table shows latch inference. Fix incomplete assignments in RTL
  ([[rtl/coding-guidelines]]).
- Hierarchy flattened: auto-ungroup; use `-no_autoungroup`/`preserve` where needed.
- Extra buffers/inverters: fanout/transition/hold constraints; check max fanout/transition.
- Different structure for the same RTL after an edit: normal; judge by QoR and equivalence.
- Constants tied: tie cells; `set_case_analysis` side effects.
- Names changed: tools rename; use `report`/name mapping or keep names for debug.
- `assign` statements: fix port nets with `set_fix_multiple_port_nets`.
- Clock gating cells inserted unexpectedly: clock-gating options enabled; check intent.

## Simulation vs synthesis mismatch

- Sensitivity list incomplete (`CDFG-360` [V]) -> simulation differs from hardware.
- Multiple drivers (`CDFG2G-622` [V]).
- `casex`/X-optimism, `x` assignment, missing default: gate-level shows X where RTL hid it.
- Blocking/nonblocking misuse, race conditions: the netlist behaves like the intended flop-based
  design, simulation shows another order.
- Initial values and `initial` blocks ignored by synthesis (`VLOGPT-37` [V]) -> gate-level starts
  differently; add reset.
- Width mismatch/truncation (`CDFG-372` [V]).
- Unsynthesizable code silently ignored: read every ignored-construct message.
- Real fix: change RTL, then prove equivalence ([[synthesis/netlist-verification]]).

## QoR gap versus expectation

1. Compare tool timing against signoff STA of the same netlist (constraint application check).
2. Constraint audit: clocks, exceptions, I/O: [[synthesis/constraints-sdc]]. A single missing
   `set_false_path` or an over-tight I/O delay can dominate WNS.
3. Library/corner: right corner, right Vt set allowed, no `dont_use` over-restriction, wire model.
4. Read the worst paths; classify depth/fanout/wire/clock.
5. Apply the playbook in order: [[synthesis/optimization-playbook]].
6. Compare topographical/physical-aware vs wire-load run: a big difference means wire.
7. If the gap persists, look for hierarchy boundary losses (flatten), datapath architecture, retiming, RTL
   restructure.

## DFT and synthesis interaction

- Scan insertion changes timing (mux in the D path): synthesize with scan-ready flops; check
  setup on scan enable and hold on scan paths.
- Scan chain failures in DRC: [[dft/scan-and-atpg]].

## Equivalence failures after synthesis

See [[synthesis/netlist-verification]], [[synopsys/formality-guide]], [[cadence/conformal-guide]]. First rule
out missing mapping info (SVF/do file), then constants (scan enable) and black boxes.

## Evidence to keep

The first error line, count of warnings by ID, key reports (check_design, check_timing, QoR),
tool version, script and libraries.

## Related pages

[[synthesis/synthesis-guide]], [[synthesis/optimization-playbook]], [[reference/symptom-index]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
