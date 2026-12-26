# Floorplanning and power planning: size, macros, pins, power grid and early checks

The floorplan fixes the die, core, macro positions, pin positions and power grid. Later stages can
repair timing, but they cannot repair a bad floorplan, so spend effort here and check early with
quick placement and global-route estimates.

## Inputs

Netlist (hierarchy, macros), constraints (SDC), libraries and LEF/NDM, technology (layers, tracks),
power intent (UPF), IO/pad plan, package/bump information, block budget (for hierarchical flows),
target utilization and aspect ratio, power numbers and grid rules.

## Die and core size

- Core area = standard-cell area / target utilization + macro area (+ blockages, halos). Start from
  the synthesis cell area including estimated buffers and clock tree growth (10 to 20 percent).
- Utilization targets: typical starting points are 60 to 75 percent of placeable area for
  standard-cell regions, lower (40 to 60) for congestion-prone or routing-layer-limited designs
  and higher for easy designs; the project's methodology and the node decide [R]. Raise it only
  after congestion and timing close.
- Aspect ratio near 1 unless pad or package constrain; long thin cores lengthen wires.
- Row/site: rows align with the library's site; row direction alternation (flip) for power rail
  sharing.

## Macros (memories, IP)

- Place macros on the periphery with pins facing the core; keep channel widths between macros wide
  enough for routing: rule of thumb: channel width proportional to the number of nets crossing
  (pins per side times pitch) [R]. Start with generous halos and trim later.
- Orient macro pin sides toward the logic they connect to. Pin-access layers and macro-to-macro
  connectivity decide placement; use data-flow (the netlist graph) to cluster related macros.
- Halos and keepouts: prevent std cells right at macro edges (pin access, power routing,
  congestion); `create_keepout_margin` / `add_halo` style commands.
- Hard macros should be fixed (do not move) once chosen; soft guidance (placement regions) for
  hierarchical modules where needed.
- Timing: macro-to-register paths can be long; check them with a quick placement before locking.
- Channelless designs (macro array): ensure pin access and power connect.

## Pins and I/O

- Place pins to follow the logical neighbours: connect order along edges, spread across layers per
  track to avoid pin-density hotspots.
- Respect min spacing and track positions; use pin placement with timing/congestion driven options
  after a coarse placement so pins follow cell connectivity.
- Pads and I/O rings in full chips follow the package ball map; constraint changes ripple through.

## Power plan

- Standard-cell rails (M1 or M2) in rows; stripes on mid/high layers; rings around the core and
  macros; vias connecting layers at crossings. Choose widths and pitches from IR drop and EM
  budgets (current per layer) and routing-resource trade-offs: more power wires, fewer signal tracks.
- Macros need their own PG connections: ring/stripe over or around; connect macro pins.
- Tap and endcap cells: place per foundry rule (latch-up, well ties) at fixed intervals before
  placement; fillers and decap cells come late.
- Power switches (MTCMOS) and always-on rails for power-gated domains: see
  [[physical/low-power-implementation]].
- Early check: static IR estimates (RedHawk, Voltus, tool's own) after coarse placement; if the
  grid is under-sized change it now.

## Early checks (do before committing)

1. Pre-placement design checks: unresolved cells, floating pins, unplaced macros.
2. Coarse placement (create_placement / global place) then `report_congestion` or global route:
   look for macro-induced hotspots and pin-density hotspots.
3. Timing estimate: run quick optimization; look at long macro paths.
4. Power connectivity: `check_pg_drc`/`verify_connectivity`-style checks (names differ per tool).
5. Utilization after macros and keepouts, "placeable area" report.

## Hierarchical floorplanning

- Partition the chip by function and timing; budget the interface timing (clock latency targets,
  I/O delays) and pin positions per block; abstracts (ILM, LEF/timing models) allow concurrent block
  work. Rerun budgets whenever block timing changes.
- Feedthrough: nets crossing blocks need ports and buffers; plan feedthrough channels.

## Typical mistakes

- Minimal channel widths -> routing congestion at macros.
- Macro pins facing away from logic -> long wires.
- Under-sized power grid -> IR drop found at signoff.
- Utilization too high at the start -> failed legalization and congestion.
- Floorplan frozen before SDC is stable -> clocks/IO budget changes force a redo.

## Related pages

[[physical/hierarchical-and-tiled-design]], [[physical/placement]], [[physical/power-integrity-and-signoff]], [[synopsys/icc2-fusion-guide]],
[[cadence/innovus-guide]], [[debug/physical-debug]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
