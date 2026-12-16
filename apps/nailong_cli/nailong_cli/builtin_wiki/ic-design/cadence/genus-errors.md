# Genus messages: CDFG, ELABUTL, VLOGPT, GLO, LBR, TIM and what to do about them

Genus messages end with an ID in brackets, e.g. `Bitwidth mismatch in assignment. [CDFG-372]`. The
prefix names the subsystem: VLOGPT (Verilog parser), CDFG (control data flow graph: elaboration and
inference), CDFG2G (CDFG to generic), ELABUTL (elaboration utilities and checks), GLO (generic logic
optimization), LBR (library reader), TIM and SDC (timing and constraints) [V/R]. Confidence: `[V]`
means confirmed in a public checklist; `[R]` means recalled. The authoritative explanation is the
message reference for the release (`man <ID>` or `help <ID>` may work) [R].

## Elaboration and inference (check these in every run)

| ID | Message | Tag | Meaning and action |
|---|---|---|---|
| CDFG-360 | Referenced signals are not added in sensitivity list | V | simulation vs synthesis mismatch risk; add the signal or use `@*`/`always_comb` |
| CDFG-361 | Signal is not referenced within the process, but is in the sensitivity list | V | extra sensitivity; clean up |
| CDFG-372 | Bitwidth mismatch in assignment | V | truncation or extension; verify it is intended, fix widths |
| CDFG-472 | Unreachable statements for case item | V | dead code, overlapped case items; check the intent |
| CDFG-485 | Loop condition is always false | V | loop never runs; check bounds and constants |
| CDFG-500 | Unused module input ports | V | an input does not influence anything; missing logic or an unused port |
| CDFG-508 | Removing unused register | V | the flop or latch for an unused signal is deleted; if you need it set `hdl_preserve_unused_registers true` or use the pragma |
| CDFG-771 | Replaced logic with a constant value | V | constant propagation; check it is expected |
| CDFG-772 | Removed unused code identified during constant propagation | V | same |
| CDFG2G-622 | Signal or variable has multiple drivers | V | simulation/synthesis mismatch risk; each signal needs one driver |
| ELABUTL-123 / 128 | Undriven module output port | V | output never assigned; connect or tie |
| ELABUTL-124 / 129 | Unconnected instance input port detected | V | run `check_design`, read "Undriven Port(s)/Pin(s)"; confirm the connection is expected |
| ELABUTL-125 / 130 | Undriven signal detected | V | signal read but never written |
| ELABUTL-127 / 131 | Undriven module input port | V | top-level input unconnected |
| ELABUTL-132 | Unused instance port | V | port not used |
| VLOGPT-37 | Ignoring unsynthesizable construct | V | initial/final/program/property/sequence/covergroup/checker block, drive strength, system task enable, reg initial value, specify block are ignored; check that nothing needed was ignored |
| VLOGPT-650 | Cannot open files | V | wrong path in `read_hdl` or include |
| VLOGPT-28 | Reference to non-existent package | V | the package file is not read before use; add it first in `read_hdl` |

## Optimization events

| ID | Message | Tag | Meaning and action |
|---|---|---|---|
| GLO-12 / GLO-13 | Replacing a flip-flop with a logic constant 0 / 1 | V | the flop never changes, often because an input is tied or reset-only; check for a missing connection or dead feature |
| GLO-32 | Deleting sequential instances not driving any primary outputs | V | registers removed because nothing observes them: confirm the feature is intentional, not a broken output |
| GLO-34 | Deleting instances not driving any primary outputs | V | combinational logic removed likewise |
| GLO-45 | Replacing the synchronous part of an always feeding-back flip-flop with a logic constant | V | self-held flop; check enable/reset logic |

A long list of GLO deletions after a design change is a strong signal that an output or an enable
was disconnected.

## Library and timing

| ID | Message | Tag | Meaning and action |
|---|---|---|---|
| LBR-436 | Attribute 'max_fanout' on output/inout pin is not defined in the library | V | library data incompleteness; informational unless the flow relies on the limit; do not edit the library, tell the library owner |
| TIM-306 and SDC-202 | seen together after `syn_generic` in a flow-kit run | R | usually constraint issues (clock, pin or object not found); read the full text for the object |

Library `LBR-` messages are very common and mostly informational (missing optional attributes). A
`LBR` error about a missing cell, a syntax error in the `.lib`, or "library not found" blocks the
flow and needs the file path fixed.

## Procedure for an unexpected Genus failure

1. Search the log for the first `Error` and the message ID. Count all warnings by ID.
2. `check_design -unresolved`, then `check_design` for connectivity issues.
3. For constraints: `check_timing_intent`, `report_timing -unconstrained`.
4. For a flow-kit run (`run_syn_generic` returned but with errors): inspect the stage log
   individually (the flow step's log file), not just the master log.
5. Re-run with higher message verbosity only if the message was suppressed.

## Related pages

[[cadence/genus-guide]], [[debug/synthesis-debug]], [[rtl/coding-guidelines]], [[synopsys/design-compiler-errors]].
