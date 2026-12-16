# RTL optimization for performance, power and area (PPA)

Most PPA is decided before synthesis. A synthesis tool can size, buffer and restructure, but it
cannot change the architecture, the logic depth between registers, the fanout structure or the
protocol. Optimize in this order: architecture, microarchitecture, RTL structure, constraints,
tool settings.

## 1. Know the target and measure first

- State the clock period, area and power budget. Synthesize early (a first-pass netlist in hours,
  not weeks) and read the critical path report. Do not optimize a guess.
- Use the report: the top 10 critical paths grouped by endpoint tell you whether the problem is
  one block, one structure (a wide mux, a comparator) or everything.
- Look at logic levels and fanout on the critical path before cell delay: a path of 25 gates at 40
  ps each cannot meet 500 ps.

## 2. Timing: shorten the longest register-to-register path

- Pipelining: split the path; see [[rtl/fsm-and-datapath]] for rules and traps.
- Retiming: move registers to balance stage delays. Let the tool retime when it can (Design
  Compiler `compile_ultra -retime`, Genus `set_db retime true` on the design [R]); do it by hand
  when equivalence checking must stay simple or the tool cannot see across a hierarchy boundary.
- Logic restructuring: replace long if/else priority chains with parallel selects; precompute
  select signals a cycle early; use one-hot state.
- Reduce fanout of critical signals by duplicating the driving register, with duplicates marked
  not to merge; or register a replicated enable per block.
- Reduce operand width: do you need 32 bits of precision here? Fewer bits means shorter carry
  chains and less area and power.
- Arithmetic structure: write sums of several operands as one expression for carry-save trees; a
  multiply-accumulate as one expression; avoid multipliers in feedback loops.
- Move non-critical work out of the critical stage (late arriving signals get the shortest logic).
- Avoid wide comparators and priority encoders on the cycle's critical path; use incremental
  detection or registered flags.
- Boundaries: register module outputs; the synthesis tool optimizes inside a hierarchy and across
  it only when flattened.

## 3. Area

- Share resources: one adder or multiplier time-multiplexed with a mux when the throughput allows.
  Tools do resource sharing for mutually exclusive branches of one `case` or `if`.
- Remove redundant logic: constant propagation, unused registers (tools remove them; Genus reports
  `CDFG-508` "Removing unused register" and `GLO-32` deletions [V]); check these lists are
  intended, not a missed connection.
- Use memories for storage, not flop arrays.
- Reduce reset on datapath registers; reset costs area and routing.
- Do not duplicate logic that the tool can share; check the area report by hierarchy.
- Choose encodings: binary counters vs one-hot FSMs; use one-hot only when speed needs it.
- Smaller FSMs: factor large FSMs into a controller plus datapath.
- Library choices: use the high-density library variant when speed is not critical (a project
  decision).
- Check the cell mix: lots of buffers and inverters means a fanout or timing problem upstream.

## 4. Power

- Clock gating and enables: see [[rtl/low-power-rtl]]. Typically the largest dynamic saving.
- Reduce activity: hold values, use enables, gray encodings, avoid toggling wide buses.
- Operand isolation for large idle units.
- Voltage and frequency scaling, multi-Vt and power gating are architecture and library decisions.
- Measure with realistic switching activity: annotate simulation activity (SAIF/VCD or FSDB) into
  the power tool; default or vectorless activity is a poor guide for optimization decisions.

## 5. Constraint-side levers (cheap, often large)

- Correct constraints: unconstrained or over-constrained paths waste effort. See
  [[synthesis/constraints-sdc]].
- Path groups and critical range so the tool works on the near-critical paths, not only the single
  worst one.
- Multicycle and false paths only where the design really guarantees them; every wrong exception
  hides a bug.
- Clock uncertainty and I/O delays at realistic values, not a safety margin of 30 percent.

## 6. Tool-side levers (after RTL and constraints are sound)

See [[synthesis/optimization-playbook]]: effort levels, retiming, ungrouping, flattening, high
effort area recovery, sizing and Vt swapping, incremental optimization. Treat tool options as the
last 5 to 15 percent, not the first.

## 7. Verify the optimization

- Run the same regression after each optimization; equivalence checking RTL vs RTL (old vs new)
  where possible; formal sequential equivalence for retimed or restructured logic.
- Compare PPA with identical constraints and libraries; record before/after numbers.
- A small slack gain from a seed change or a tool switch is noise; require repeatability across
  two or three runs.

## Anti-patterns

- Adding pipeline stages until timing passes without checking latency requirements and the extra
  area and power of the registers.
- Declaring false paths to clean the report.
- Flattening everything: long runtime and hard to debug; hierarchical synthesis with budgeting is
  safer on big designs.
- Optimizing the synthesis result when the real limit will be wire delay at layout: check a
  physical-aware synthesis run before heavy RTL surgery.

## Related pages

[[rtl/fsm-and-datapath]], [[synthesis/optimization-playbook]], [[physical/timing-closure]],
[[reference/rules-of-thumb]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
