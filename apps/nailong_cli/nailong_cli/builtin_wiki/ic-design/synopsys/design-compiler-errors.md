# Design Compiler errors and warnings: LINK-5, UID-341, UID-58, UID-993, latches, loops, QoR

Design Compiler prints each message with an ID in parentheses, e.g. `Error: ... (UID-58)`.
Look up an ID with `man <ID>` at the `dc_shell` prompt [R]. Confidence tags: `[V]` confirmed in a
public source, `[R]` recalled; IDs and wording can differ by release. Always find the FIRST
message in the log; read the text, not just the ID.

## Setup and file errors

| Message | Tag | Meaning and cause | Fix |
|---|---|---|---|
| `Error: Cannot read file 'x.db'. (UID-58)` | V | library file not found or not readable: wrong `search_path`, wrong file name, environment not sourced, no read permission, a file name starting with a dot | check the path, `ls` the file, source the tool environment, fix `target_library`/`link_library` |
| `Error: Could not read the following target libraries:` | V | one or more entries in `target_library` failed to load; the names follow | fix each listed library |
| `Error: Cannot find the specified driving cell in memory. (UID-993)` | V | `set_driving_cell -lib_cell X` names a cell not in any loaded library | use the exact lib cell name; include the library in `link_library` |
| `ERROR ./file.v is redefined` | V | the same file is listed twice in the analyze/read list | remove the duplicate; this error must be fixed |
| `Error: Current design is not defined. (UID-4)` | R | a command that needs a design ran before `current_design`/`link` | set `current_design top` |
| `Warning: Can't find port/clock/pin/cell 'x' in design 'y'. (UID-95)` | R | a constraint names an object that does not exist (typo, hierarchy changed, flattened name) | check names with `get_ports`, `get_pins`; fix the SDC |
| `sh: dc_shell: command not found` or cannot execute | V | environment/PATH not set up | source the site setup; this is an environment problem |

## Link and elaboration

| Message | Tag | Meaning and cause | Fix |
|---|---|---|---|
| `Warning: Unable to resolve reference 'foo' in 'bar'. (LINK-5)` | V | instance `foo` in design `bar` refers to a module or cell that is not found | add the missing file to `analyze`, or the library to `link_library` |
| `Warning: Design 'xxx' has 'N' unresolved references. For more detailed information, use the "link" command. (UID-341)` | V | summary of the above | run `link`; fix every one: otherwise synthesis appears to succeed but the cells have zero area and the netlist is incomplete |
| warnings on `Inferred memory devices` with `Latch` entries | R | the elaboration table lists flops and latches; a `Latch` row means an incomplete assignment in combinational code | add default assignments in RTL, see [[rtl/coding-guidelines]] |
| `Warning: ... the design contains N high-fanout / constants` | R | informational | review high fanout |
| module not found during `elaborate` | R | name or parameter spelling; library not analyzed in the same `WORK` library | analyze first, `elaborate` the right name |
| parameter errors during elaborate | R | parameter name not in module; type mismatch | check the spelling and the `-parameters` string format |

## Check-design findings (read `report` after `check_design`)

- Unconnected input pins on instances: either a deliberate tie-off or a missing connection; the log
  lists each.
- Multiple drivers on a net, or ports connected to the same net: needs `set_fix_multiple_port_nets`
  for netlist output; multiple drivers on one net is a design bug.
- Combinational feedback loops: DC reports the loop; timing arcs are broken to continue; fix the
  RTL: an unintended loop is a bug.
- Unloaded or undriven nets and ports: confirm intended.
- Design has no clock/unconstrained: from `check_timing`.

## Timing and optimization messages

| Message or situation | Meaning | Fix |
|---|---|---|
| Timing loop detected (OPT-150 style) | combinational loop in the timing graph | find and remove the loop; if a real loop is functional (rare), break with `set_disable_timing` after review |
| `report_constraint` shows max_transition / max_capacitance violations | wrong constraint values, huge fanout, library limits | check units and values; buffer; raise drive; see [[synthesis/optimization-playbook]] |
| WNS unchanged after many `compile_ultra -incremental` | structural limit (logic depth, wire-load model, over-constraint) | see [[debug/synthesis-debug]] |
| optimization trading area for timing then reverting | conflicting constraints (`set_max_area 0` with a hard period) | review priority; relax what is not required |
| `report_timing` shows no path or "no constrained paths" | clock not applied to the endpoints; missing I/O delay | `check_timing`, `report_clock` |
| huge negative slack on I/O paths | unrealistic I/O delays or missing driving cell/load | review the SDC |

## Messages from DFT or compile options

- Warnings about `dont_touch` cells or `set_size_only`: constraints you or the library set; the tool
  honors them and reports when they block fixes.
- `Information:` lines (for example `Updating design information... (UID-85)` [R]) are informational.

## What to do when the ID is unknown

1. `man <ID>` for the explanation.
2. Search this wiki for the ID, then the message text.
3. Search the vendor message reference for the release (SolvNet article for the ID) [R].
4. Reproduce on a minimal design if needed.

## Related pages

[[synopsys/design-compiler-guide]], [[debug/synthesis-debug]], [[synthesis/constraints-sdc]],
[[reference/symptom-index]].
