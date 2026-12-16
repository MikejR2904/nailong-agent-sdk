# Clocks, resets and clock-domain crossing (CDC): design rules and verification

Clock and reset structure causes more silicon failures than most logic bugs, and simulation rarely
shows them. Design the structure first; verify it with static CDC and reset analysis tools.

## Clock plan

- List every clock: source, frequency, relationship to others (synchronous, derived with fixed
  ratio, asynchronous). Domains with no fixed phase relationship are asynchronous.
- Generate derived clocks from a counter or PLL output only in a dedicated, reviewed clock module;
  describe them as generated clocks in the SDC (see [[synthesis/constraints-sdc]]).
- Clock gating: use library integrated clock-gating cells (ICG) or let the synthesis tool insert
  them (`-gate_clock` style options); do not gate a clock with an AND gate in RTL.
- Never use a data signal as a clock. If a design needs a slow clock, use a clock enable.
- Clock muxes: switching between asynchronous clocks needs a glitch-free mux with handshake and
  reset of both sides. Avoid dynamic switching where possible; use a static select at reset.

## Reset plan

- Choose polarity and style once. The common rule: asynchronous assertion, synchronous
  deassertion, per clock domain.

```systemverilog
// reset synchronizer: asserts immediately, releases in step with clk
logic rst_meta, rst_sync_n;
always_ff @(posedge clk or negedge arst_n)
  if (!arst_n) {rst_sync_n, rst_meta} <= 2'b00;
  else         {rst_sync_n, rst_meta} <= {rst_meta, 1'b1};
```

- Reset removal is the hard part of asynchronous resets: a removal that violates recovery time, or
  that reaches different flops in different clock cycles, leaves the design in an inconsistent
  state. A two-flop reset synchronizer fixes both; its release takes about two clock edges
  [S:cummings2002reset].
- Use the synchronized reset only inside its own clock domain. Resets that cross domains need
  their own synchronizer per domain.
- Reset ordering: if one domain must be out of reset before another, sequence it with a
  handshake, not with an assumption about delay.
- Do not reset with combinational logic derived from data; gating a reset glitches it. Use a
  registered reset from a reset controller.
- Reset must reach every flop that needs it, within the reset-tree timing (recovery and removal
  checks, see [[debug/timing-debug]]).
- Reset-domain-crossing (RDC) problems: a flop in one reset domain driving a flop in another reset
  domain can capture garbage when only one resets. Run reset analysis in the static tools.

## Crossing a signal between clock domains

Every signal that goes from one asynchronous domain to another needs a defined scheme:

| Signal kind | Scheme |
|---|---|
| Single-bit level, slow-changing (status, configuration static during operation) | two-flop (or three-flop for high frequency/low failure rate) synchronizer in the receiving domain; source must hold the value for more than two destination cycles |
| Single-bit pulse | toggle synchronizer: toggle a flop in the source, synchronize, edge-detect in the destination; or a pulse stretcher; pulses closer than the synchronization time are lost |
| Multi-bit data that changes together | never sync each bit separately; use a handshake (req/ack with data held stable) or an async FIFO |
| Counters/pointers | Gray code so only one bit changes per step, then synchronize |
| Streaming data | asynchronous FIFO with Gray pointers |
| Reset | reset synchronizer |

Metastability and failure rate: a synchronizer fails when its first flop is still unresolved when
the next stage samples it. The mean time between failures has the form
`MTBF = exp(t_r / tau) / (T_w * f_clk * f_data)`, where `t_r` is the resolution time the stage
allows, `tau` the flop's resolution time constant, `T_w` its metastability window, `f_clk` the
sampling clock and `f_data` the rate of data events. Each extra synchronizer stage adds about one
clock period to `t_r`, so MTBF grows exponentially with stages, and faster clocks shrink `t_r`.
Get `tau` and `T_w` from the library or foundry characterization for the corner in use, and do
not reuse numbers from another process [S:ginosar2011]. Later work reports that some multi-stage
MTBF models overestimate the margin, so keep a margin over the calculated value
[S:ginosar2014].

Rules for synchronizers:

- Keep the first flop's output going to ONLY the second flop. No logic between synchronizer flops
  and no fan-out from the first stage.
- Source side should be registered output (a flop), not combinational logic, so no glitch is
  sampled.
- Mark the synchronizer cells so the physical flow places them close together and does not retime
  or merge them (library synchronizer cells, or `dont_touch` and `dont_merge` attributes).
- Do not reconverge two separately synchronized bits of the same data into the same logic: they
  can arrive in different cycles.
- Never feed an asynchronous input into combinational logic that fans out to more than one flop.

## Asynchronous FIFO checklist

1. Pointers are one bit wider than the memory address. The write pointer is Gray coded and passes
   through a pair of synchronizer flops into the read domain; the read pointer likewise into the
   write domain. Only one Gray bit changes per step, so the multi-bit pointer can be synchronized
   safely [S:cummings2002fifo].
2. Empty is generated in the read domain: the read pointer equals the synchronized write pointer,
   extra bit included. Full is generated in the write domain: the extra bit differs and the rest
   equals. With Gray pointers the full test is not a plain compare of the extra-bit pointers,
   because a Gray code is symmetric apart from its top bit: full needs the top two bits of the two
   pointers to differ and every other bit to be equal [S:cummings2002fifo].
3. Assertion and removal differ: full and empty are asserted exactly when the condition happens
   (relative to the local pointer and the synchronized remote one) and are removed late, because
   the other pointer needs synchronizer cycles to arrive. Late removal is safe; never remove a flag
   early [S:cummings2002fifo].
4. Depth is a power of two. Useful Gray counters have power-of-two lengths; an even length that is
   not a power of two is possible but its conversions are not simple, and no odd length exists
   [S:cummings2002fifo].
5. The memory has independent read and write ports on two clocks.
6. Reset both sides, and keep traffic stopped until both domains are out of reset.
7. Constrain pointer crossings with `set_max_delay -datapath_only` (or the project method) and
   set the bus skew limit so Gray pointers do not skew by more than one source period.

## Verification of CDC

- Static CDC analysis (Synopsys SpyGlass CDC / VC SpyGlass, Cadence Conformal CDC / similar) finds
  missing synchronizers, reconvergence, glitch-prone sources, multi-bit crossings, combinational
  logic before a synchronizer. Run it from the RTL stage and again on the netlist.
- Review each reported crossing by type: structural (needs a fix) or protocol (needs a protocol
  assertion or a waiver with an explanation). Never waive a whole module.
- Dynamic checks: simulate with randomized clock phase/jitter between domains (some simulators
  support CDC metastability injection) to exercise corner cases. A directed test with aligned
  clocks proves nothing about CDC.
- Formal CDC protocol checks (a pulse is wide enough, a handshake never drops request early) are
  assertions on the crossing: see [[verification/assertions-sva]].
- Timing constraints: asynchronous clock groups (`set_clock_groups -asynchronous`) tell STA not to
  time paths between domains. Do not assume a `set_max_delay` on a crossing still applies once its
  clocks are in such a group: in PrimeTime-style tools a clock-group exception behaves like a false
  path, and a false path takes precedence over a max-delay, so the bound can be silently ignored
  unless the group is declared to allow paths (an option such as `-allow_paths`) [R]. Check with
  the tool's exception report (for ignored exceptions, `report_exceptions -ignored`) [R], and
  either keep the crossing out of the group and bound it with `set_max_delay -datapath_only`, or use
  the allow-paths form. The result must show the pointer crossings constrained, not unconstrained. Over-using clock groups hides real synchronous paths: see
  [[synthesis/constraints-sdc]].

## Typical bugs

- Multi-bit bus crossing with per-bit synchronizers (data tears).
- Pulse crossing from a fast clock to a slow clock without stretching (pulse lost).
- Reset deasserted asynchronously in one domain (metastability on release).
- Enable crossing synchronized but the data it qualifies not stable yet.
- Derived clock created in RTL with no generated clock constraint (the tool treats it as data).
- Clock gating with a combinational enable that can glitch.
- Handshake signals sampled in the wrong domain after reset.

## Related pages

[[rtl/lint-and-static-checks]], [[rtl/coding-guidelines]], [[synopsys/spyglass-guide]],
[[verification/formal-verification]], [[physical/clock-tree-synthesis]].

Source tags `[S:key]` name entries in [[reference/bibliography]]; they are explained in [[start-here]].
