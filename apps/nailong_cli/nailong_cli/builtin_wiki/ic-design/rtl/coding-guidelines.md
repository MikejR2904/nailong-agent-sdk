# RTL coding guidelines: clean, synthesizable, verifiable Verilog and SystemVerilog

Goal: RTL that simulates the way it synthesizes, reads without surprises, passes lint, and gives
the tools freedom to optimize. Prefer SystemVerilog constructs that state intent (`always_ff`,
`always_comb`, `logic`, enums, packages) when the toolchain supports them.

## File and module hygiene

- One module per file; file name equals module name. Keep a single file list in compile order
  (packages first, then interfaces, then modules, top last).
- Use ANSI-style port lists with direction and type; one port per line, grouped by interface,
  with a short comment for units or protocol.
- Put `` `default_nettype none `` at the top of each file (and restore `wire` at the end if
  third-party files follow) so a misspelled signal is an error, not a silent 1-bit wire.
- Use `` `timescale `` consistently in simulation-only files; RTL for synthesis does not need it,
  but mixed timescales across files cause hard-to-read waveform and delay bugs.
- Parameters: `parameter` for module interface, `localparam` for derived values. Do not override
  `localparam`. Give every parameter a default and a unit or meaning in a comment.
- Names: lowercase with underscores for signals; `UPPER_CASE` for parameters and enum values;
  suffixes `_n` active low, `_q` register output, `_d` register input (next value), `_i`/`_o`
  for ports if the project uses them. Do not reuse a name at two scopes.

## Sequential logic template

```systemverilog
always_ff @(posedge clk or negedge rst_n) begin
  if (!rst_n) q <= '0;
  else if (en) q <= d;
end
```

- Use nonblocking (`<=`) in clocked blocks and blocking (`=`) in combinational blocks. Never mix
  them for the same variable. The classic eight guidelines also say: use nonblocking assignments
  for latches and for an `always` block that holds both sequential and combinational logic; do not
  mix blocking and nonblocking assignments in one `always` block; do not assign one variable from
  more than one `always` block; and do not use `#0` delays. The author reports that following them
  removes most simulation races [S:cummings2000].
- One clock and one edge per `always_ff`. Do not clock a register on both edges unless the design
  is intended for it and the library has the cell.
- Asynchronous assert, synchronous deassert reset is the usual safe style, see
  [[rtl/clock-reset-cdc]]. Pick one reset style per project (async-low or sync) and keep it.
- Reset only what needs reset. Pure datapath registers behind a valid bit can be left without
  reset, which saves area and reset-tree load, as long as no X reaches an output or control.
- Gate clocks only through the approved clock-gating cell or a library ICG; never with plain
  logic on the clock path.

## Combinational logic template

```systemverilog
always_comb begin
  y = '0;               // default assignment first: no latch
  case (sel)
    2'd0: y = a;
    2'd1: y = b;
    default: y = '0;
  endcase
end
```

- Assign every output on every path: give a default at the top of the block. A missing branch
  infers a latch.
- Use `always_comb` (it computes its own sensitivity list). With plain Verilog use `always @(*)`,
  never a hand-written list.
- Avoid `casex`. Use `casez` only with `?` as a don't care in a pattern, and consider `inside`
  in SystemVerilog. `unique case` / `priority case` assert intent and let tools remove or keep
  the priority logic; use them only when the condition is true, because simulation checks them
  and synthesis trusts them.
- Do not assign `x` to outputs as a don't care in synthesizable code unless you accept that
  simulation and synthesis can differ. Prefer a constant and let the optimizer choose.
- No combinational loops, including through a case that feeds back. Loops are caught by
  `check_design` and lint, but keep them out of RTL.

## Widths, signs and arithmetic

- Size every constant: `4'd3`, `'0`, `'1`, not bare `3`. Bare integers are 32-bit and signed, which
  silently widens expressions and changes comparison results.
- Make assignment widths match; use explicit casts or slices where truncation is intended and
  comment it. Lint flags width mismatch; synthesis tools emit a mismatch message too (Genus
  `CDFG-372` "Bitwidth mismatch in assignment" [V]).
- Do not mix signed and unsigned operands in one expression. If any operand is unsigned the whole
  expression is evaluated unsigned. Declare `logic signed` deliberately and sign-extend with
  `$signed()` on the whole operand.
- Carry and overflow: size the result of an addition as `max(width) + 1` if the carry matters.
- Division, modulo and `**` are expensive or unsupported in hardware; use shifts, constants that
  are powers of two, or instantiate a divider IP.
- Reductions (`|x`, `&x`, `^x`) and shifts by variables are fine, but a large variable shifter
  costs area and delay: see [[rtl/fsm-and-datapath]].

## Hierarchy, interfaces and generate

- Connect ports by name (`.a(a)`), never by position. Connect or tie off every port; an unconnected
  input floats to `z` in simulation.
- Use `generate for/if` with `genvar` for parametrized structure; label every generate block.
- Keep module boundaries registered where the timing budget crosses them: outputs from flops,
  inputs into flops, so one module's logic does not extend into the next.
- Do not use hierarchical references (`top.u1.sig`) in synthesizable code.
- SystemVerilog interfaces and structs are fine in many flows, but check that the synthesis and
  equivalence tools in your flow support the ones you use (packed structs and `typedef enum` are
  almost universally fine; interfaces with modports are version dependent).

## Memories and registers arrays

- Infer memories from templates the library compiler recognizes (synchronous read, synchronous
  write, one `always_ff`); otherwise instantiate the memory macro. A large `logic [W-1:0] mem [N]`
  array with asynchronous read becomes flops, not an SRAM.
- Reset of a memory array by a `for` loop creates a reset on every bit: area explosion. Do not.

## Things that do not belong in synthesizable RTL

`initial` blocks (except FPGA-targeted initial values), `#delay`, `force/release`, `fork/join`,
`$display` outside `ifndef SYNTHESIS`, real numbers, file I/O, classes and dynamic arrays, `wait`,
`program` blocks, assertions without a guard where the flow does not synthesize them. Synthesis
tools list the ignored ones: Genus `VLOGPT-37` "Ignoring unsynthesizable construct" names initial,
final, program, property, sequence, covergroup, checker, specify and others [V].

## Verification friendliness

- Make state observable: name internal signals meaningfully; keep FSM state as an enum so
  waveforms show names.
- Add assertions at module boundaries and for protocol rules (see [[verification/assertions-sva]]),
  guarded so synthesis ignores them.
- Provide a way to reach every state in simulation without hierarchical forces: reset, input
  controls.
- Avoid dependence on simulator race behaviour: do not drive a signal from two processes; do not
  sample a signal in the same time step it changes from testbench code (use clocking blocks, see
  [[verification/testbench-coding]]).

## Quick self-review list

1. Every `always_comb` has defaults; every `case` has `default`.
2. No latches reported by the synthesis log or lint.
3. Only `<=` in `always_ff`, only `=` in `always_comb`.
4. No signal driven from more than one block or continuous assign.
5. All widths explicit and matching; all constants sized.
6. One clock per block; resets consistent; no gated clock made from logic.
7. No `x`/`z` use except top-level tri-state pads; no simulation constructs outside guards.
8. Names, comments and port list readable by someone who did not write the module.

## Related pages

[[rtl/fsm-and-datapath]], [[rtl/clock-reset-cdc]], [[rtl/lint-and-static-checks]],
[[rtl/optimization-for-ppa]], [[synopsys/design-compiler-errors]], [[cadence/genus-errors]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
