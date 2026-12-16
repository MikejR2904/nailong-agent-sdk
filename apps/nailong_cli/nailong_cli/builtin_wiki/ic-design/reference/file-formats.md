# EDA file formats: who writes them, who reads them, what goes wrong

| Format | Meaning | Written by | Read by | Common problem |
|---|---|---|---|---|
| `.v`, `.sv` | RTL or gate netlist | designer, synthesis | everything | unsupported syntax, escaped names, missing files |
| `.f` / filelist | list of sources and options | designer | simulators, synthesis | wrong order, relative paths |
| `.lib` (Liberty) | cell timing, power, area | library vendor | synthesis, STA, P&R | wrong corner, version, missing macro |
| `.db` / `.ldb` | compiled Liberty | `lc_shell`/library compiler | Synopsys/Cadence tools | built from a different `.lib` |
| `.lef` | physical cell abstracts and technology | library vendor | P&R | technology LEF must be read first; unit mismatch |
| `.tf` / NDM | technology file / design library data (Synopsys) | foundry/library prep | ICC2/Fusion | missing frame or timing view |
| `.def` | design exchange: placement, routing, PG | P&R | P&R, extraction, LVS | scale/unit, name escaping |
| `.sdc` | timing constraints | designer, tools | synthesis, STA, P&R | names not found, mode mix-ups |
| `.upf` / `.cpf` | power intent | designer | simulators, synthesis, P&R, checkers | hierarchy mismatch |
| `.sdf` | back-annotated delays | STA, DC, P&R | gate-level simulation | name mismatch, wrong corner, 0 percent annotation |
| `.spef` / `.dspf` | extracted parasitics | StarRC, Quantus | STA | net names mismatch, wrong corner |
| `.saif` / `.vcd` / `.fsdb` | switching activity or waveforms | simulation | power tools, debuggers | huge files, scope mismatch |
| `.svf` | Synopsys verification guidance | Design Compiler | Formality | mismatch with netlist version |
| `.tcl` | scripts | everyone | tools | tool-version command differences |
| `.gds` / `.oas` | layout | P&R streamout | DRC/LVS, mask house | layer map, text, units |
| `.itf`, `.tluplus`, QRC tech | RC technology | foundry | extraction | wrong corner pairing |
| `.stil` / SCANDEF | scan test protocol and chains | DFT tools | ATPG, P&R | stale vs netlist |
| `.ddc` | Synopsys design database | Design Compiler | DC, ICC2 | version |
| `.mmmc` / `.view` | Cadence MMMC definitions | designer | Innovus, Tempus | mixing corner and mode |

## Rules

- Treat library, LEF, tech and rule-deck files as read-only. Report data problems to the owner.
- Record versions and checksums of foundry data in the run log.
- A file in the right format from the wrong stage (an old SDC, a SPEF from before an ECO) is the
  most common silent failure; compare timestamps and netlist names.

## Related pages

[[flow/overview]], [[reference/command-map]].
