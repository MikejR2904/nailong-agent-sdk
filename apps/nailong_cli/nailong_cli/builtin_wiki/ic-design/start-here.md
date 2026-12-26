# Start here: IC design wiki (digital RTL to GDSII, Synopsys and Cadence)

This wiki is a working reference for an agent doing digital IC design with Synopsys and Cadence
tools: how the flow fits together, how to write and verify RTL, how to run each tool, what its
errors mean, and how to optimize timing, area and power. Read this page first, then follow the
links for the stage you are in.

## How to use it

- Searching: `wiki_search` is lexical. Search with the exact message ID or a distinctive phrase
  from the log (for example `LINK-5`, `IMPCCOPT-4082`, `Unresolved modules`, `setup violation`).
  Search by tool name plus symptom when you have no ID (`formality failing points retiming`).
- Reading: open the best two pages fully before acting. A snippet can drop the condition that
  changes the answer.
- Order of attack for any failure: (1) find the FIRST error in the log, not the last; (2) look the
  message up with the tool's own help (below); (3) read the matching "errors" page here; (4) read
  the stage guide and the debug page; (5) change one thing, rerun, compare.
- Never answer from memory when a page here or the tool's own message help can be checked.

## Confidence tags

Entries that name a tool message, command or flag carry a tag when it matters:

- `[V]` the wording or behaviour was confirmed in a public source when this wiki was written.
- `[R]` recalled from experience with the tool and NOT re-confirmed; the exact ID, flag spelling
  or wording can differ between releases. Confirm with the tool's own help before relying on it.
- `[S:key]` a method, rule or number that was checked against a book or paper; `key` names the
  entry in [[reference/bibliography]], which says how much of the source was read (full text,
  excerpt, or table of contents only). [[reference/verification-log]] lists what was confirmed,
  corrected and not yet checked.
- No tag: general method or industry-standard concept that does not depend on a tool release.

Tool command syntax changes between releases (Cadence moved from `set_attribute` to `set_db` and
from `setAnalysisMode` style to Stylus commands; Synopsys keeps old commands with new options).
Always run the tool's help for the command and read the version banner in the log first.

## Look up a message with the tool itself

| Tool | How | Tag |
|---|---|---|
| Innovus | `man IMPVL-209` (any message ID) prints the explanation | [V] |
| Xcelium | `xmhelp xmvlog CUVMUR` (tool name, then code) | [V] |
| Design Compiler, PrimeTime, ICC2/Fusion Compiler | `man <ID>` at the tool prompt, for example `man LINK-5` | [R] |
| Genus | `man <ID>` or `help <ID>` at the `@genus` prompt; the message reference of the release lists every ID | [R] |
| VCS | message text names the mnemonic in brackets, e.g. `Error-[URMI]`; `vcs -help` and the VCS user guide list them | [R] |
| Formality, Conformal | the tool prints a message ID with each warning or error; use `man` / `help` as above | [R] |

## Map by stage

1. Whole flow, handoffs and exit criteria: [[flow/overview]], [[flow/checklists]], and how an agent
   should work: [[flow/agent-playbook]].
2. Writing RTL: [[rtl/coding-guidelines]], [[rtl/fsm-and-datapath]], [[rtl/clock-reset-cdc]],
   [[rtl/lint-and-static-checks]], [[rtl/low-power-rtl]], [[rtl/optimization-for-ppa]],
   [[rtl/arithmetic-architectures]]. By block type: [[rtl/handshakes-and-interfaces]] (valid/ready,
   skid buffers, AXI), [[rtl/memories-and-sram]], [[rtl/riscv-core-design]], [[rtl/systolic-arrays]].
3. Functional verification: [[verification/strategy]], [[verification/testbench-coding]],
   [[verification/uvm-guide]], [[verification/assertions-sva]], [[verification/coverage-closure]],
   [[verification/formal-verification]], [[verification/gate-level-simulation]]. Before you
   report a pass: [[verification/proving-checks-can-fail]].
4. Debugging: [[debug/simulation-debug]], [[debug/synthesis-debug]], [[debug/timing-debug]],
   [[debug/physical-debug]].
5. Synopsys tools: [[synopsys/vcs-guide]], [[synopsys/vcs-errors]], [[synopsys/verdi-guide]],
   [[synopsys/design-compiler-guide]], [[synopsys/design-compiler-errors]],
   [[synopsys/formality-guide]], [[synopsys/primetime-guide]], [[synopsys/primetime-errors]],
   [[synopsys/icc2-fusion-guide]], [[synopsys/icc2-errors]], [[synopsys/spyglass-guide]].
6. Cadence tools: [[cadence/xcelium-guide]], [[cadence/xcelium-errors]], [[cadence/genus-guide]],
   [[cadence/genus-errors]], [[cadence/innovus-guide]], [[cadence/innovus-errors]],
   [[cadence/conformal-guide]], [[cadence/jaspergold-guide]],
   [[cadence/tempus-voltus-quantus-guide]].
7. Synthesis and netlist: [[synthesis/constraints-sdc]], [[synthesis/synthesis-guide]],
   [[synthesis/netlist-verification]], [[synthesis/optimization-playbook]], [[dft/scan-and-atpg]].
8. Physical design: [[physical/floorplanning]], [[physical/placement]],
   [[physical/clock-tree-synthesis]], [[physical/routing-and-si]], [[physical/timing-closure]],
   [[physical/power-integrity-and-signoff]], [[physical/low-power-implementation]],
   [[physical/hierarchical-and-tiled-design]] (hard blocks, budgets, abutted tiles).
9. Reference: [[reference/symptom-index]], [[reference/command-map]], [[reference/file-formats]],
   [[reference/rules-of-thumb]], [[reference/glossary]], [[reference/open-source-flow]],
   [[reference/openroad-flow-guide]] (OpenROAD-flow-scripts settings, outputs, failures).
10. Sources and research: [[reference/bibliography]] (the books and papers and how much of each was
    read), [[reference/verification-log]] (what was checked against them), and
    [[reference/research-optimizations]] (methods from papers and how to judge new claims).

## Scope and limits

- Covered: digital synthesizable design in Verilog/SystemVerilog, simulation, formal, synthesis,
  DFT, equivalence checking, static timing, place and route, signoff. Not covered: analog and
  mixed-signal (Virtuoso, Spectre), FPGA flows, full-chip analog-on-top methodology.
- Numbers (utilization, skew, margins) are starting points, not rules. The process node, library
  and the project's own methodology document override them. Say so when you rely on one.
- Tool messages quoted here are examples of the commonest ones, not a complete catalog. The
  vendor message reference for the installed release is the authority.
- Licenses, paths and environment modules differ per site. A failure that names a license, a
  missing executable or a permission is an environment problem, not a design bug: see
  [[flow/agent-playbook]].
