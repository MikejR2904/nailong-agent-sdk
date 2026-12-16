# Command map: Synopsys, Cadence and open-source equivalents by task

Commands are common usage in current-ish releases; confirm in the tool [R]. "-" means no direct
equivalent.

| Task | Synopsys | Cadence | Open source |
|---|---|---|---|
| Compile + simulate | `vcs`, `simv` | `xrun` (`xmvlog`, `xmelab`, `xmsim`) | Verilator `verilator --binary`, Icarus `iverilog`/`vvp`, cocotb |
| Debug GUI | Verdi | SimVision, Indago | GTKWave |
| Waveform dump | `$fsdbDumpvars`, `$vcdpluson` | `$shm_probe`, `probe -create` | `$dumpvars` (VCD) |
| Coverage | `-cm`, `urg` | `-coverage`, `imc` | Verilator `--coverage` |
| Lint | SpyGlass | HAL | Verilator `--lint-only -Wall` |
| CDC | SpyGlass CDC | Conformal CDC | - |
| Formal property | VC Formal | JasperGold `prove` | SymbiYosys |
| Read RTL | `analyze`, `elaborate` | `read_hdl`, `elaborate` | Yosys `read_verilog -sv` |
| Libraries | `target_library`, `link_library` | `read_libs`, `init_lib_search_path` | Yosys `read_liberty` |
| Constraints | `read_sdc`, `create_clock` | `read_sdc`, `create_clock` | OpenSTA `read_sdc` |
| Synthesize | `compile_ultra` | `syn_generic`, `syn_map`, `syn_opt` | Yosys `synth`, `abc` |
| Timing report | `report_timing` | `report_timing` | OpenSTA `report_checks` |
| Check design | `check_design`, `check_timing` | `check_design`, `check_timing_intent` | OpenSTA `check_setup` |
| Write netlist | `write -format verilog` | `write_hdl` | Yosys `write_verilog` |
| Equivalence | Formality | Conformal LEC | Yosys `equiv_*`, SymbiYosys |
| Floorplan | `initialize_floorplan` | `create_floorplan`/`floorPlan` | OpenROAD `initialize_floorplan` |
| Power grid | `compile_pg` | `add_rings`, `add_stripes`, `route_special` | OpenROAD `pdngen` |
| Place | `place_opt`, `compile_fusion` | `place_opt_design` (`placeDesign`) | OpenROAD `global_placement`, `detailed_placement` |
| CTS | `clock_opt` | `ccopt_design` | OpenROAD `clock_tree_synthesis` |
| Route | `route_auto`, `route_opt` | `route_design` | OpenROAD `global_route`, `detailed_route` |
| STA signoff | PrimeTime | Tempus | OpenSTA |
| Extraction | StarRC | Quantus | OpenRCX |
| IR/power | RedHawk, PrimePower | Voltus | OpenROAD `analyze_power_grid` |
| DRC/LVS | IC Validator | Pegasus | Magic, KLayout, Netgen |
| DFT/ATPG | DFT Compiler, TestMAX | Modus | Fault, Yosys-based flows |
| Message help | `man <ID>` | `man <ID>` (Innovus), `xmhelp` (Xcelium) | tool docs |

## Naming differences

- Synopsys uses `set_app_var`/`set_app_options`; Cadence Stylus uses `set_db`/`get_db`; legacy
  Cadence used `set_attribute`/`setXxxMode`.
- ICC2 "blocks" and NDM libraries vs Innovus databases and LEF/DEF.
- Synopsys: MCMM via scenarios; Cadence: MMMC views (library set, RC corner, delay corner, constraint mode,
  analysis view).

## Related pages

[[reference/open-source-flow]], [[start-here]].
