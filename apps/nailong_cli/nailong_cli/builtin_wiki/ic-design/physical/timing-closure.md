# Timing closure: setup and hold fixing, ECO methods, MCMM and a decision procedure

Closure means every setup, hold, DRV and clock check passes in all scenarios (modes x corners) with
signoff-quality extraction and derating. Work from root cause to ECO.

## Principles

- Constraints and clocks first. Most "timing problems" are constraint, clock-definition or derate
  setup problems; verify them before optimizing ([[synthesis/constraints-sdc]], [[debug/timing-debug]]).
- Fix by class: DRV (max transition/cap/fanout) first, then setup, then hold. Hold last, and with
  clocks propagated and fully extracted.
- Use the tools' optimization first (post-route optimization with timing, SI and leakage awareness).
  Use manual ECOs for the stubborn few.
- After every change re-check the other metric: setup fixes can break hold, hold fixes add area and
  power; DRV fixes shift timing.
- Work in descending order of violation magnitude, by cluster (same startpoint/endpoint block or
  same net), not endpoint by endpoint.

## Setup fixing techniques (cheapest first)

1. Upsizing the driver, or downsizing the load: change cell strength on the critical path.
2. Vt swapping: lower-Vt cells on critical paths (leakage cost); budget leakage.
3. Buffering/repeaters on long nets; remove unnecessary buffers on short ones; split high fanout (buffer
   tree, cloning the driver).
4. Layer promotion: assign long critical nets to upper layers (lower RC) with NDR width.
5. Logic restructuring, pin swapping (put the late-arriving signal on the fastest pin), gate
   merging/splitting, reduce load cap.
6. Placement fixes: move critical cells closer, relocate macros, reduce congestion detours.
7. Useful skew: delay capture clock or advance launch clock; limited by hold on neighbours.
8. Reduce margins that are not needed (over-pessimistic uncertainty, derate) only with agreement
   and evidence.
9. Pipeline or RTL fix when the path is architecturally too long (go back to
   [[rtl/optimization-for-ppa]]).

## Hold fixing techniques

- Insert delay cells/buffers on short data paths (preferably near the endpoint to avoid hurting
  other paths on the same net): the tool inserts the minimum number of cells to reach the hold target
  plus margin.
- Fix after CTS and after route with final skew; do not over-fix pre-CTS with ideal clocks.
- Reduce clock skew where it is the cause; lock-up latches for scan chains across domains.
- Check the same endpoint's setup afterwards. Hold buffers on setup-critical path pairs are
  expensive: prefer fixing the short branch.
- Watch the OCV derating: hold at fast corners with clock late/data early is the worst case.

## DRV fixing

- Max transition: buffer long nets, upsize drivers, check the max_transition constraint and the library limits.
- Max capacitance: reduce load, use stronger driver.
- Max fanout: buffer tree.
- Check units. A wrong unit in `set_max_transition` creates thousands of violations.

## MCMM (multi-corner multi-mode)

- Scenarios = mode x corner. Hold is usually worst at fast corners, setup at slow corners (inverted
  temperature effects at advanced nodes make this node-dependent: check all). Optimize with the dominant
  scenarios; verify with all.
- Keep scenario setup identical between implementation and signoff.
- Dominating scenario analysis reduces runtime: tools can merge similar corners.

## ECO types

| Type | Use |
|---|---|
| Timing ECO (netlist) | sizing, buffering, Vt swap, clone: tool-generated from PrimeTime/Tempus (`fix_eco_timing`, signoff ECO) |
| Functional ECO | spare cells, metal-only change: needs LEC and re-signoff ([[synthesis/netlist-verification]]) |
| Physical ECO | reroute for DRC |
| Power ECO | add decap, strengthen grid |

Apply ECOs through the implementation tool (so placement and routing remain legal), re-extract,
and re-run signoff. Keep each ECO as a small, reviewable change set.

## Decision procedure for a failing path

1. Is the path real? Check constraints: clock relationship, exceptions, derating. If it should be a
   false/multicycle path, justify in design terms, not in timing terms.
2. Where does the delay go? Cells vs wires: if wire dominates, placement/layer; if cell dominates,
   sizing/Vt/logic depth; if clock skew, CTS.
3. Pick the cheapest fix in the lists above; apply; check effect on other paths.
4. If not closed after tool optimization, apply targeted ECOs; if a cluster remains, change
   floorplan, pipelining or the architecture.
5. Track convergence: WNS, TNS, failing endpoints per iteration. If metrics stall or oscillate,
   change strategy.

## Related pages

[[physical/clock-tree-synthesis]], [[physical/routing-and-si]], [[synopsys/primetime-guide]],
[[cadence/tempus-voltus-quantus-guide]], [[debug/timing-debug]].
