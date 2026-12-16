# Cadence Conformal guide: logic equivalence checking (LEC), constraints, non-equivalence debug

Conformal LEC (`lec`) proves equivalence between a golden design (RTL or a previous netlist) and a
revised design (netlist) at the compare points, like Formality ([[synopsys/formality-guide]]).
Commands are in "dofile" form; confirm in `help` [R].

## Flow (dofile)

```
set log file lec.log -replace
read library -liberty -both std.lib sram.lib
read design -verilog -golden rtl/top.v rtl/a.v
read design -verilog -revised out/top.v
set root module top -both
// information from the synthesis tool (Genus write_do_lec writes it):
dofile out/lec.do
set system mode lec
add compared points -all
compare
report verification
report compare data -class nonequivalent
report unmapped points
```

- `read design -golden/-revised`: the two sides. The `read library` for cell models. Many flows read
  the dofile written by synthesis (`write_do_lec`) that contains the mapping information (retiming,
  merged or removed registers, renaming) [R].
- `set system mode lec` after reading and before comparing: that is when the tool maps compare
  points. `compare` runs; `report verification` shows the summary: equivalent, non-equivalent, aborted,
  not-compared counts.

## Reading the result

| Result | Meaning | Action |
|---|---|---|
| Equivalent, all points | designs match | record; check unmapped and ignored points |
| Non-equivalent points | logic differs at that point | debug: see below |
| Aborted points | tool gave up (hard cones) | longer effort, hierarchical compare, or abstractions |
| Unmapped points | no counterpart (extra/removed registers, renamed) | explain: retiming, merging, optimization; use the synthesis dofile; map manually only with a reason |
| Extra / not-compared | logic present in one side only | check ties, scan logic, test pins |

An "equivalent" result with many unmapped points checked nothing for those points.

## Common causes of non-equivalence

- Missing synthesis mapping information: retimed, merged or constant registers appear unmapped or
  non-equivalent. Use the dofile or SVF equivalent from the same synthesis run.
- Constraints: scan enable, test mode, tie-offs, mode pins must be set to operating values in both
  designs: `add pin constraints 0 scan_enable -both`.
- Black boxes: modules without models are black boxes; both sides must treat them the same;
  `report black box`.
- Different initial values/X handling: RTL X behaviours vs netlist; RTL `casex`/X assignment.
- Clock gating, latches, tri-states, bidirectional pads: flags such as `set flatten model
  -gated_clock` (and options for latch) control how the tool models them [R].
- Real functional bugs from manual netlist edits (ECO), wrong tie, wrong polarity.

## Debugging non-equivalent points

1. `report compare data -class nonequivalent` lists them; open the first in the GUI or use `analyze
   nonequivalent` / `diagnose` to see the differing cone and an input counterexample [R].
2. Check that the cone's inputs are mapped correctly and the constraints are right. A wrong mapping or
   constant looks like a bug.
3. Compare the cones: the diagnosis highlights the first difference in logic structure.
4. Fix the root cause class (setup, mapping, real difference) then compare again.
5. Check for Genus options that cause differences (for example datapath optimizations are verified,
   but unsupported ones need extra settings).

## Hierarchical and incremental

- For large designs, compare module by module (`set root module` per block, `-both`), then top.
- After ECO: verify golden = previous netlist, revised = ECO netlist, so only changed logic is
  compared quickly.

## Practical rules

- Always list the constraints you applied: each is an assumption.
- Do not map points manually to get green results; if manual mapping is required, record the pair
  and reason.
- Re-run LEC at every netlist handoff; see [[synthesis/netlist-verification]].

## Related pages

[[synthesis/netlist-verification]], [[cadence/genus-guide]], [[synopsys/formality-guide]], [[debug/synthesis-debug]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
