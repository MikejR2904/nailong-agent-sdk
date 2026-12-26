# Hierarchical and tiled implementation: hard blocks, budgets and abutment

Use when a design is too large for one flat run, repeats the same block many times, or reuses a
finished block. General method unless tagged; tags are explained in [[start-here]].

## Flat or hierarchical

| Choose flat | Choose hierarchical |
|---|---|
| the run fits in time and memory | the flat run takes days or does not fit |
| logic between blocks needs optimization | the same block repeats many times |
| one team, one schedule | blocks have owners, or are reused |

Hierarchy costs quality at the borders: no optimization across them, extra margin, pins fixed early.
Do not split a design that a flat run can finish.

## Where to cut

- Cut at registered interfaces. Register all block outputs, and inputs too if the budget is tight.
- Keep a clock domain, a power domain and a test partition inside one block.
- Avoid a combinational path that enters a block and leaves it again (feedthrough logic).
- Few, short, point-to-point connections between blocks. Count the nets that cross the cut.

## Order of work

1. Top floorplan with block outlines and pin sides.
2. Budgets: give each block input and output delays that add up to one period:
   `launch delay in A + top wire + capture delay in B + setup + uncertainty <= period`.
3. Harden the block: place, clock tree, route, signoff at all corners used by the top.
4. Create the views: timing model, abstract LEF, netlist, GDS, power model.
5. Assemble the top with the models. Analyze it once more with full block netlists and parasitics.

## Timing models

- Extracted timing model (Liberty): small, hides the inside. Valid only in the range of input slews,
  loads and clocks for which it was made.
- Interface logic model or abstract: keeps the netlist up to the first registers. More accurate at the
  border, larger.
- Final signoff: flat, or with full block data. Models are for iteration.

Traps: a model from a different corner or mode than the top; clock latency inside the block missing
at the top, which gives false setup or hold violations; block constraints that do not match the
top constraints. Compare the exception lists of block and top line by line.

## Clocks

Each block has its own tree with a known insertion delay. The top tree must compensate for it, so
report the insertion delay of each block at each corner. Hold between blocks suffers most, since the
two trees share little common path. Keep some hold margin at the borders.

## Tiled arrays that connect by abutment

For repeated tiles (processing elements, memory banks, mesh routers), pins on one edge touch the pins
of the neighbour, and no top-level routing is needed between tiles.

- Opposite edges need matching pins: same layer, same offset, same order. Check by script, comparing
  the coordinates of each output pin with the matching input pin of the neighbour.
- Pin offsets and tile size must be multiples of the routing pitch AND of the placement site and row
  height. Otherwise the second tile is off the track grid.
- Power straps continue across the edge: same layer, width and offset.
- Cells near the edge must not violate spacing or well rules against the mirrored or repeated
  neighbour. Run DRC on a 2 x 2 array, not on one tile. One clean tile proves nothing about borders.
- All instances are identical, so the critical tile decides. Constrain the tile for the worst position:
  edge drivers, longest clock path.
- Clock: a tree over the tiles, or forwarding from tile to tile. Forwarding is simple and builds up
  skew, which is safe between neighbours only if hold is checked in both directions.
- Unused inputs at the array edge need ties. Position is given by input pins, not by parameters, or
  the tiles are no longer identical.

## Open flow

OpenROAD-flow-scripts names the sub-blocks in `BLOCKS` and builds them as hard macros of the parent
[S:orfsdocs]. See [[reference/openroad-flow-guide]].

## Checks before handing over a block

- Timing clean at every corner and mode of the top; slack to budget reported per interface pin.
- LEF pins agree with the GDS and with the port list of the netlist.
- LEF blockages cover the layers the block uses, so that the top router avoids them.
- Antenna data for the pins in LEF.
- DRC and LVS clean alone, and again after assembly.
- Equivalence between RTL and final block netlist.

## Related pages

[[physical/floorplanning]], [[physical/clock-tree-synthesis]], [[physical/timing-closure]],
[[synthesis/constraints-sdc]], [[rtl/systolic-arrays]], [[rtl/memories-and-sram]].
