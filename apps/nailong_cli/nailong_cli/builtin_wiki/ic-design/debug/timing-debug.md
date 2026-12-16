# Timing debug playbook: reading path reports, violation types and a diagnostic order

## Slack, in one place

Setup slack = (capture clock edge time + capture clock path delay - clock uncertainty - setup time
- derate effects) - (launch clock edge + launch clock path + clk-to-Q + data path delay). Positive
is met. Hold slack = (data arrival, earliest) - (capture clock arrival + hold time + uncertainty).
Recovery/removal are setup/hold checks on asynchronous set/reset deassertion.

- WNS: worst negative slack; TNS: sum of negative slacks across endpoints; FEP (failing endpoint
  count) shows breadth.
- Path groups: by clock and I/O; compare WNS per group.

## Reading a path report

1. Startpoint, endpoint, path group, path type (max/min), the clock edges and the launching and
   capturing clock names.
2. Clock network delay (ideal or propagated), source latency, clock uncertainty, CRPR credit.
3. Data path stages: each cell delay and wire delay, fanout, transition, capacitance, crosstalk delta.
4. Data arrival time, required time, slack.
5. Derates (OCV) applied and path-based vs graph-based result.

What to look for:

| Observation | Meaning |
|---|---|
| One stage with a huge delay | weak driver, large load, long wire, high transition: size/buffer |
| Many stages of small delay | logic depth: RTL restructure/pipeline |
| Large wire delay share | placement/floorplan issue; layer promotion |
| High fanout stage | buffer/clone |
| Big transition on a clock pin | CTS/clock net problem |
| Large positive clock skew helping/hurting | CTS or useful skew side effect |
| Crosstalk delta large | SI: spacing, shielding, victim sizing |
| CRPR credit missing | check CRPR enabled and clock reconvergence |
| Launch/capture clocks unexpected | wrong clock relationship in constraints |
| Path crossing a clock-domain boundary | should be false path/max delay: constraints bug |
| Latch time borrowing | path borrowing from next stage: examine downstream path |
| Required time with huge uncertainty | wrong margin constant |

## Violation types and first actions

| Type | Typical cause | First actions |
|---|---|---|
| Setup, reg-to-reg | logic depth, weak sizing, wire | see [[physical/timing-closure]] |
| Setup, input-to-reg | tight input delay, long routing from pins | review input delay vs interface budget; place pin/macro nearer |
| Setup, reg-to-output | output delay too large, long path | same, plus output buffer sizing |
| Setup, in-to-out feedthrough | combinational path through block | check budget; add register |
| Hold, reg-to-reg | skew, short path | fix after CTS, add delay cells |
| Hold on I/O | input delay min too small, clock latency | check min input delay and latency constraints |
| Recovery/removal | async reset deassertion path | reset tree/buffering; reset synchronizer placement |
| Clock gating setup/hold | enable arrives late/early to gate | restructure enable logic, latch-based gating, gate nearer to the root |
| Min pulse width | clock duty or gated clock | see library min pulse; avoid narrow pulses |
| Max transition/cap/fanout | long nets, weak drivers | buffer, size, limit consistency |
| Unconstrained | missing constraints | `check_timing`, SDC fix |

## Diagnostic order

1. Is the failing path constrained correctly? Confirm clocks, relationships, I/O delays and exceptions
   ([[synthesis/constraints-sdc]]).
2. Same libraries, corner, extraction, derates, SI, clock propagation as the reference run? If a
   result disagrees with another tool, align these before debugging.
3. Cluster the failures: by endpoint block, clock, startpoint. One cluster, one cause.
4. Inspect the worst path and two samples from the cluster.
5. Decide the class: logic depth vs wire vs clock vs constraint.
6. Apply the class's fix, re-run, compare WNS/TNS/FEP and check hold and DRV.

## Common traps

- Ideal vs propagated clocks: pre-CTS numbers ignore clock latency/skew. Don't compare to post-CTS.
- Mixing corner libraries with wrong RC corner.
- Clock uncertainty copied from pre-CTS into post-CTS signoff (too pessimistic) or pre-CTS missing
  (too optimistic).
- A false path set from a source group that also covers a real synchronous path.
- Multicycle path without hold adjustment: hold explosion.
- Latch borrowing mistaken for a violation or the reverse.
- Reading graph-based pessimism as real: re-time the failing path with path-based analysis.
- Generated clock defined at the wrong pin: clock appears to have a wrong period at endpoints.

## Tool commands (see tool pages for details)

PrimeTime: `report_timing`, `check_timing`, `report_analysis_coverage`, `report_clock_timing`, `report_si_bottleneck`.
Tempus/Innovus: `report_timing`, `time_design`, `report_clocks`, `report_constraint`. Design Compiler/Genus:
`report_timing`, `report_qor`, `report_constraint`/`report_timing -unconstrained`. See
[[synopsys/primetime-guide]], [[cadence/tempus-voltus-quantus-guide]].

## Related pages

[[physical/timing-closure]], [[synopsys/primetime-errors]], [[synthesis/optimization-playbook]].
