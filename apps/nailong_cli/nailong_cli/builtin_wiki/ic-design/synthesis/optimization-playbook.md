# Synthesis optimization playbook: timing, area and power, in the order that works

Do these in order. Earlier items are cheaper and bigger than later ones. Measure after each change,
keep the previous result, change one thing at a time. Commands are Design Compiler (DC) and Genus
spellings where useful; confirm options with `man`/`help` [R].

## Step 0: be sure the problem is real

- Constraints correct (clocks, I/O delays, exceptions) and applied: [[synthesis/constraints-sdc]].
- No unresolved references; library corner right; wire model right (topographical or physical-aware
  synthesis, not wire-load, at advanced nodes).
- Compare the synthesis tool's timing with a PrimeTime run on the same netlist. A big gap is a
  constraint or modeling difference, not an optimization limit.

## Step 1: understand the critical paths

- `report_timing` on the top 10 and the worst per path group. Record: logic levels, largest cell
  delays, fanout, transitions, whether the path is in one block or spread.
- Classes: (a) deep logic from RTL structure, (b) high fanout net, (c) large wire/transition (physical
  issue), (d) I/O path with tight external delay, (e) clock gating or latch borrowing, (f) hierarchy
  boundary prevents optimization.

## Step 2: tool-side moves in order of cost

1. Effort: higher effort for the failing steps (DC `compile_ultra -timing_high_effort_script`; Genus
   raise `syn_map_effort`/`syn_opt_effort`).
2. Path groups and critical range: `group_path` with `-critical_range` so the tool works on near-critical
   paths too; group per clock and I/O.
3. Ungroup/flatten small or critical hierarchies so logic can restructure across boundaries
   (DC `compile_ultra` auto-ungroups small ones; `ungroup`, `-no_autoungroup` to stop).
4. Retiming: DC `compile_ultra -retime`; Genus `set_db retime true` [R]. Requires LEC support
   (SVF/do file). Not for blocks with strict register interfaces.
5. Boundary optimization: allow the tool to push constants and remove unused ports across
   hierarchy (`set_boundary_optimization`, and Genus equivalent).
6. Datapath: allow architecture selection for adders/multipliers (DesignWare in Synopsys;
   Genus datapath engine); check `report_resources` to see what was chosen; for stubborn cases,
   instantiate a specific architecture (carry-save, Booth) or pipeline.
7. Sizing and buffering: `compile_ultra -incremental`, Genus `syn_opt`; set realistic max
   fanout/transition rules so it does not buffer wastefully.
8. Library choices: allow faster/larger cells or lower-Vt where leakage budget permits; remove
   `dont_use` entries that are not required.
9. Physical-aware synthesis (`compile_ultra -spg`, Genus iSpatial): usually the largest remaining
   gain on advanced nodes because wire load is real.

## Step 3: RTL-side moves (bigger gains, cost design time)

See [[rtl/fsm-and-datapath]] and [[rtl/optimization-for-ppa]]: pipeline, retime by hand, restructure
priority logic, reduce fanout by duplication, precompute selects, reduce width, remove unnecessary
resets, share resources.

## Area recovery

- Relax timing where there is slack: area recovery happens in the tool when the clock period is
  realistic; avoid over-tight clocks that force upsizing everywhere.
- Use smaller library cells and multi-bit flops where allowed (`multibit` mapping options), area-
  oriented libraries for non-critical blocks.
- Reduce hierarchy duplication (flatten identical instances if the design allows) and share
  logic.
- Remove redundant registers (check `report_register` / Genus `CDFG-508`/`GLO-32` messages are
  intended).
- Memory: use compiled macros rather than flop arrays.
- Check area by hierarchy to find the outlier blocks.

## Power optimization

- Clock gating at synthesis (`-gate_clock`, Genus clock gating options): check gated-flop
  percentage, enable timing.
- Multi-Vt: `set_leakage_optimization true` in DC; Genus leakage/dynamic power optimization settings;
  provide multi-Vt libraries and slack.
- Activity-driven: read SAIF/VCD so the tool targets the high-toggle nets; vectorless activity
  mis-targets.
- Operand isolation (RTL or tool-supported), memory enable gating, bus holding.
- Low-power structures (UPF) in synthesis: isolation, level shifters, retention: verify.

## Design-rule fixing (before QoR chasing)

- Max transition and max capacitance: usually fixed by buffering and sizing; if remaining violations
  are on huge nets (resets, enables, scan enable), leave them to the physical tools (buffer trees
  in CTS-like steps) and make sure they are marked correctly.
- High-fanout nets: do not buffer clock or reset nets in synthesis unless the flow says so; for
  reset and scan enable, the physical flow builds the tree.

## Hold fixing

Hold is fixed after CTS where clock arrival is known. Do not fix hold in synthesis with ideal
clocks (it adds buffers that become wrong or wasted after CTS) unless the flow demands it.

## Anti-patterns

- Using `set_max_area 0` and a very aggressive clock together, then blaming the tool.
- Adding false paths to clear violations.
- Compiling repeatedly with `-incremental` on a bad constraint set.
- Over-using `dont_touch` so the optimizer cannot work.
- Changing the library corner or wire model between runs and comparing results.
- Declaring victory by a seed-dependent slack difference of a few picoseconds.

## Record keeping

For each optimization: change, reason, QoR before/after (WNS, TNS, endpoint count, area, power,
runtime), and side effects. Keep the best netlist plus all inputs.

## Related pages

[[rtl/optimization-for-ppa]], [[physical/timing-closure]], [[debug/synthesis-debug]],
[[synopsys/design-compiler-guide]], [[cadence/genus-guide]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
