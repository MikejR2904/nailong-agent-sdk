# Open-source flow: Verilator, Icarus, cocotb, Yosys, OpenSTA, OpenROAD, KLayout, Magic

Use when commercial licenses or foundry data are unavailable, in a sandbox, or for quick
prototyping. Concepts transfer; scripts and PDK details do not. Commands are common usage [R].

## Simulation and verification

- Verilator: `verilator --binary --timing -Wall --trace top.sv tb.sv` builds a fast cycle-based
  C++ model (use `--lint-only -Wall` for lint). Supports much SystemVerilog; not full UVM.
- Icarus Verilog: `iverilog -g2012 -o sim top.sv tb.sv; vvp sim` event-driven, full-delay Verilog,
  fewer SV features.
- cocotb: Python testbenches over Icarus, Verilator or commercial simulators: coroutines, easy
  randomization and models.
- SymbiYosys (`sby`): formal property checking and equivalence from SVA subset.
- GTKWave views VCD/FST waveforms.
- Coverage: Verilator `--coverage` and `verilator_coverage` reports.

## Synthesis

- Yosys: `read_verilog -sv top.sv; synth -top top; dfflibmap -liberty std.lib; abc -liberty std.lib;
  opt_clean; write_verilog -noattr out.v; stat -liberty std.lib` for a basic flow; the `synth_*`
  scripts exist for targets. Constraints via ABC `-D period` for timing-driven mapping.
- Check: `check`, `stat`, equivalence (`equiv_make`, `equiv_induct`), `hierarchy -check -top top`.

## Timing and physical

- OpenSTA: `read_liberty`, `read_verilog`, `link_design`, `read_sdc`, `report_checks`, `report_wns`,
  `report_tns`, `check_setup`. SDC and Tcl feel like PrimeTime.
- OpenROAD (via OpenROAD-flow-scripts, ORFS): `make DESIGN_CONFIG=...` runs synthesis, floorplan,
  place, CTS, route, with logs and reports per stage. Commands: `initialize_floorplan`, `pdngen`,
  `global_placement`, `repair_design`, `repair_timing`, `clock_tree_synthesis`, `global_route`,
  `detailed_route`, `report_checks`.
- KLayout and Magic: layout viewers and DRC; Netgen: LVS; OpenRCX/OpenRoad extraction.
- Open PDKs: SkyWater sky130, GlobalFoundries gf180mcu, IHP SG13G2. Data are public but have
  quirks: follow the flow kit's guidance.

## Mapping from commercial concepts

| Commercial | Open source |
|---|---|
| Design Compiler / Genus | Yosys + ABC |
| PrimeTime / Tempus | OpenSTA |
| ICC2 / Innovus | OpenROAD |
| StarRC / Quantus | OpenRCX |
| Calibre / Pegasus | KLayout DRC, Magic, Netgen |
| JasperGold / VC Formal | SymbiYosys |
| VCS / Xcelium | Verilator, Icarus |

## Cautions

- Open-source tools differ in language support and strictness: lint differently. A design that
  passes Verilator may fail a commercial parser and vice versa.
- Results are not signoff for commercial foundries.
- Record tool versions: these projects change fast.

## Related pages

[[reference/openroad-flow-guide]], [[rtl/riscv-core-design]],
[[verification/proving-checks-can-fail]], [[reference/command-map]], [[start-here]].
