# Logic synthesis guide: stages, inputs, sanity checks, reading results, netlist rules

Synthesis converts RTL to a gate-level netlist mapped to a standard-cell library under timing,
area, power and design-rule constraints. Same ideas in Design Compiler/Fusion Compiler
([[synopsys/design-compiler-guide]]) and Genus ([[cadence/genus-guide]]).

## What synthesis does

1. Translation: RTL to a generic technology-independent representation (infers flops, latches,
   adders, muxes, memories).
2. Logic optimization: restructuring, constant propagation, sharing, redundancy removal.
3. Mapping: choose library cells; arithmetic via a datapath engine.
4. Optimization: sizing, buffering, restructuring, Vt selection, to meet constraints.
5. Output: netlist, constraints, reports, verification information.

## Inputs checklist

- Libraries for the intended corner (usually worst-case setup corner for synthesis); correct
  `target_library`/`link_library` (or Genus `read_libs`) including macros.
- RTL file list in order; parameters; no simulation-only code; defines.
- SDC: see [[synthesis/constraints-sdc]].
- Power intent (UPF) and DFT settings when used.
- Physical information for topographical/physical-aware synthesis (LEF/NDM, floorplan hints, wire
  RC, TLU+/QRC): essential for good correlation at advanced nodes.
- Optimization settings and effort levels; don't-touch and don't-use lists from the library
  kit (for example avoid certain cells, tie cells treatment).

## Sanity checks BEFORE looking at QoR

1. No unresolved references. A synthesized netlist with unresolved references has missing logic and
   zero-area cells.
2. No unintended latches (check the elaboration summary).
3. No combinational loops.
4. Clocks defined; no unconstrained endpoints; I/O constraints present.
5. Multiple-driver and unconnected-port reports reviewed.
6. Hierarchy as intended (not auto-ungrouped unexpectedly).
7. Registers count roughly matches expectation (compare with RTL flop count): a big drop means
   logic removed.

## Reading QoR

- Timing: WNS (worst negative slack), TNS (total), number of violating endpoints. Compare by path
  group (clock domain, I/O). A small number of failing paths in one hierarchy is a different
  problem from everything failing a little.
- Design rule violations: max transition, max capacitance, max fanout. Fix DRVs first; they can
  hide timing problems.
- Area: combinational, sequential, buffer/inverter, macro. A large buffer/inverter share signals
  high-fanout or timing stress.
- Power: dynamic by clock/register/combinational groups, leakage. Use activity from simulation.
- Runtime and memory.

## Netlist rules for downstream tools

- No `assign` between ports and no feedthrough with unnamed nets (`set_fix_multiple_port_nets`,
  `change_names -rules verilog`).
- Legal hierarchical names; no escaped characters that downstream readers reject (the tool's
  `change_names` or `set_db` naming options).
- No tri-state or bidirectional logic except at pads; tie cells explicit.
- Constants: tie-high/tie-low via tie cells per library flow, not constant nets connected to many
  pins.
- Scan chains and ports defined when DFT is done: [[dft/scan-and-atpg]].

## After synthesis

Run [[synthesis/netlist-verification]]: equivalence, constraint check on the written SDC,
static lint of netlist, and a gate-level smoke simulation. Write the verification information from
the synthesis run itself.

## Hierarchical vs flat synthesis

- Flat gives the tool the most freedom (best QoR) and the longest runtime/memory.
- Hierarchical with budgets: needed for big designs; boundary registers and clear interface
  constraints help.
- Keep hierarchy where it matters for physical design (blocks, macros, power domains).

## Iteration guidance

1. Get a clean, constrained first run at low effort for quick checks.
2. Identify whether failures come from constraints, RTL structure or tool effort.
3. Fix the biggest cause only. Use [[synthesis/optimization-playbook]] for ordered steps.
4. Re-run with the same settings to measure; keep the report archive.
5. Freeze when QoR is within an agreed margin of the target; physical stages recover the rest.

## Related pages

[[debug/synthesis-debug]], [[synopsys/design-compiler-errors]], [[cadence/genus-errors]],
[[flow/checklists]].
