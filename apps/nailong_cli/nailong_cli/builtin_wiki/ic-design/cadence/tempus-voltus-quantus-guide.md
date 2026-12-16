# Cadence signoff tools: Tempus (timing), Voltus (power and IR), Quantus (extraction), Pegasus (physical verification)

These tools perform signoff analysis on the routed design. Command syntax differs per release and
per flow kit: use the vendor flow kit scripts as the base and `help <command>` for options [R]. The
concepts are the same as in [[synopsys/primetime-guide]] and [[physical/power-integrity-and-signoff]].

## Quantus (parasitic extraction)

- Reads the layout (LEF/DEF or Innovus database) and technology files (QRC technology: `qrcTechFile`,
  or the foundry `.ict`/`.itf` compiled data) and writes parasitics (SPEF, DSPF) per RC corner.
- Corners: cworst, cbest, rcworst, rcbest, typical; temperature-dependent. Use the corner set the
  foundry mandates for signoff, and match each with the right timing library corner.
- Common problems: layer map mismatch between technology data and layout, missing via/metal
  mappings, nets not found because names differ from the netlist, unextracted macro internals
  (extract macros separately or use their models). Check the extraction log for the count of
  nets extracted vs total.

## Tempus (static timing and signoff ECO)

- Reads netlist, libraries (per corner/mode), constraints, parasitics (SPEF) and, with signoff
  options, SI (crosstalk) analysis, OCV/LVF/AOCV modes, and path-based analysis.
- Typical flow: read libraries by view, read netlist and SDC, read SPEF, `update_timing`,
  `report_timing`, `report_constraint`, `report_clock`, run SI, then generate ECOs (`opt_signoff`
  style commands or `time_design -signoff`) that Innovus applies [R].
- MMMC views are defined like Innovus views: library sets, RC corner, delay corner, constraint mode.
- Checks: unconstrained endpoints, clock definitions, exceptions coverage; the same constraint
  review as in PrimeTime ([[synthesis/constraints-sdc]]).
- Correlate with the implementation engine: if Tempus and Innovus differ at the same view, check the
  RC extraction engine (signoff vs in-design), derate settings and SI.

## Voltus (power and rail analysis)

- Static power, dynamic power and IR drop/EM: needs the power grid (DEF/PG), library power models
  (`.lib` plus power-grid views/`.cdb`/`.ptiavg` data for cells), activity (VCD/FSDB/SAIF or
  vectorless), parasitics, and frequency.
- Output: IR drop maps (static/dynamic), hotspots, EM violations, power breakdown.
- Common problems: missing PG connections (floating pins), missing cell power models,
  unrealistic activity, decap not modeled. Fix by adding decaps, widening/adding stripes, adding
  vias, moving switching cells, spreading cells.

## Pegasus / physical verification

- DRC, LVS, antenna, density checks with the foundry signoff decks. Required inputs: GDS/OASIS of
  the block (with all cell and macro layouts), the schematic/netlist for LVS (Verilog or SPICE with
  power connections), rule decks and layer maps. Results are error databases viewed in the layout
  tool.
- LVS issues: unmatched nets, missing substrate/well taps (ERC), mis-labelled power, pin
  name mismatches, floating nets. DRC issues: spacing, min area, density, via rules, antenna.

## Practical rules

- Run signoff tools on the exact database that will be streamed; any later change reopens signoff.
- Use signoff extraction for signoff timing and IR; the in-design engines are for optimization.
- Archive reports with tool version and library versions.

## Related pages

[[physical/power-integrity-and-signoff]], [[physical/timing-closure]], [[cadence/innovus-guide]],
[[synopsys/primetime-guide]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
