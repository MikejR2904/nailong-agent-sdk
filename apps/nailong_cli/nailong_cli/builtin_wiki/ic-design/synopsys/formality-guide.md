# Synopsys Formality guide: equivalence checking RTL to netlist, SVF, failing points

Formality proves that a revised design (netlist) is functionally equal to a reference (RTL or the
previous netlist) at every compare point (outputs, registers, black-box pins), assuming
corresponding registers are matched. It does not prove timing. Commands are common usage; confirm
with `man <command>` [R].

## Flow

```tcl
set_svf results/top.svf                         ;# transformation guidance written by DC
read_verilog -container r -libname WORK -sv [list rtl/a.sv rtl/top.sv]
set_top r:/WORK/top
read_db slow.db                                  ;# library cells for the implementation
read_verilog -container i -libname WORK results/top.v
set_top i:/WORK/top
match
verify
report_failing_points
report_unmatched_points
```

- Reference container `r`, implementation `i`. Load libraries into the implementation (and into the
  reference if it contains cells).
- Read the SVF before `set_top` so it can guide matching (retiming, constant propagation, ungrouped
  hierarchy, FSM re-encoding, register merging). Without the SVF, those transformations show as
  failing or unmatched points.
- `match` pairs compare points by name and structure; `verify` checks each pair.
- Results: `Verification SUCCEEDED`, `FAILED` (some points not equivalent) or `INCONCLUSIVE` (ran
  out of resources, or aborted points).

## Typical causes of failing and unmatched points

| Cause | How to recognize | Fix |
|---|---|---|
| Missing/old SVF | many unmatched registers named differently; retimed registers | use the SVF from this compile; do not mix versions |
| Retiming | registers moved so no one-to-one match | SVF with retiming guidance, or run a sequential check / retime-aware verification |
| Clock gating | extra gating cells and enable registers | SVF; set clock gating options as needed |
| Constants / ties | tied inputs and constants removed in the netlist | `set_constant` on the reference matching the netlist tie, if the same condition holds in operation |
| Black boxes | modules treated as unknown | provide models; `report_black_boxes`; make sure both sides match |
| Hierarchy changes | flattened or ungrouped hierarchy | SVF; flatten both; `set_user_match` for stubborn pairs |
| Scan insertion | scan muxes and test pins added | constrain scan enable to 0 (`set_constant`) and test mode inactive during verification |
| Memory/ROM | different representation | black-box or verify separately |
| Real functional difference | failing point with a counterexample that survives a clean setup | the RTL change or the tool transformed incorrectly: debug |
| RTL X behaviour | case without default, X assignments | X-optimism difference: define behaviour; see [[rtl/coding-guidelines]] |

## Debug flow for failing points

1. `report_failing_points` and `analyze_points -failing`: Formality shows the logic cone and the
   input pattern that distinguishes both sides; it classifies the likely reason (constant, mismatch
   between ties, black box, ...).
2. Use `diagnose` to see where in the cone the difference first appears [R].
3. Decide: setup issue (SVF, constants, black boxes) or real difference.
4. Fix, `verify` again; check no `unmatched` points remain: an unmatched point is unchecked
   logic.
5. If many failing points share a root cause (one unmatched register), fix that and re-verify
   before going through the list.

## Environment settings (names vary by release) [R]

- `set hdlin_unresolved_modules black_box` to continue past missing modules (use with care: a
  black box hides logic).
- `verification_failing_point_limit` and effort controls.
- `set_dont_verify_points` to exclude a point; documented waiver only.
- `report_aborted_points` when `INCONCLUSIVE`; give hard cones more effort or split hierarchy.

## Good practice

- Verify at every handoff: RTL vs post-synthesis, post-synthesis vs post-DFT, post-synthesis vs
  post-place/route (netlist from the physical tool), and after each ECO.
- Treat `Verification SUCCEEDED` as meaningful only when: no unmatched points, no black boxes beyond
  the intended ones, constants and mode settings consistent with operation.
- Keep a log of every `set_constant`, `set_user_match`, `set_dont_verify_points` with reasons.
- Save the session or script so verification is repeatable.

## Related pages

[[synthesis/netlist-verification]], [[synopsys/design-compiler-guide]], [[cadence/conformal-guide]] (equivalent),
[[debug/synthesis-debug]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
