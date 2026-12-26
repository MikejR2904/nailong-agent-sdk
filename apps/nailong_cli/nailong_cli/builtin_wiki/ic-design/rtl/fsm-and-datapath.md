# FSM and datapath RTL patterns: coding, area and timing choices

## Finite state machines

Recommended style: two or three processes with an enum, one `always_ff` for the state register and
one `always_comb` for next state and outputs.

```systemverilog
typedef enum logic [1:0] {IDLE, LOAD, RUN, DONE} state_t;
state_t state_q, state_d;

always_ff @(posedge clk or negedge rst_n)
  if (!rst_n) state_q <= IDLE;
  else        state_q <= state_d;

always_comb begin
  state_d = state_q;                 // default: hold
  busy    = 1'b0;
  case (state_q)
    IDLE: if (start) state_d = LOAD;
    LOAD: begin busy = 1'b1; state_d = RUN; end
    RUN:  begin busy = 1'b1; if (finish) state_d = DONE; end
    DONE: state_d = IDLE;
    default: state_d = IDLE;         // recover from illegal encodings
  endcase
end
```

- Reset into a defined state. Give `default` a transition back to idle so an illegal state (from a
  single-event upset or a bad encoding) recovers.
- Registered (Moore) outputs are the safest for timing and glitch behaviour; Mealy outputs depend
  on inputs and lengthen the input-to-output path. If a registered output costs a cycle, make that
  explicit in the interface spec.
- Encoding: binary for small control FSMs where area matters; one-hot for speed and for easy
  decode (each state a flop, next-state logic is shallow) at the cost of more flops; Gray for
  counters that cross clock domains. Let the synthesis tool re-encode only if the flow allows it
  and the equivalence flow is told (Design Compiler: `fsm_auto_inferring`; Genus can re-encode;
  formal tools need the FSM information file or they report non-equivalent state flops, see
  [[synopsys/formality-guide]]).
- Never decode an FSM output from the state bits through long chains; precompute and register it.
- Separate datapath from control: the FSM issues enable and select signals, the datapath has no
  state beyond its registers.
- Test every transition in simulation and add a coverage point for each state and arc (see
  [[verification/coverage-closure]]).

## Counters and timers

- Use a down-counter with a terminal-zero compare, or a counter that wraps at a power of two, to
  avoid a wide magnitude comparator.
- A counter used across clock domains must be Gray-coded, see [[rtl/clock-reset-cdc]].
- Registered terminal-count flag: compute `count == N-2` one cycle early and register it, instead
  of comparing the full counter on the critical path.

## Pipelining

- Insert registers where a path exceeds the clock period: split the logic evenly, move
  registers rather than adding more. Add valid/ready or valid-only handshake so latency changes do
  not break correctness.
- Retime by hand when a tool cannot: place registers at narrow cut points (fewer bits crossing
  means fewer flops).
- Balance the pipeline: the slowest stage sets frequency. A stage with half the logic wastes
  area on registers for no frequency gain.
- Keep control and data aligned: if you add a stage to the data path add the same stage to its
  valid/control bits.
- Do not pipeline feedback loops (an accumulator, a CRC with state) without re-architecting: adding
  a register changes the function. Use look-ahead, carry-save forms or unrolling. This is a
  theorem, not a habit: retiming preserves function and leaves the number of registers on every
  cycle of the circuit unchanged, so it can move registers around a loop but never add one; the
  fix that does change the loop is to run c interleaved streams through it (c-slow circuits,
  which the same paper analyzes) [S:leiserson1991].

## Arithmetic

- Adders: `+` is usually mapped to the library's best adder for the timing constraint (carry
  lookahead, parallel prefix) by the synthesis tool's datapath engine (DesignWare in Synopsys,
  the datapath engine in Genus). The families it chooses between, and their costs, are in
  [[rtl/arithmetic-architectures]]. Write `a + b + c` as one expression so the tool can build a
  carry-save tree; breaking it into separate registered sums prevents sharing.
- Multipliers: write `a * b` and let the tool choose Booth or other recoding; for constant
  multiplication write the constant so it becomes shift-and-add. Pipelining a multiplier is
  usually the right move before trying to tune it.
- Comparators: a magnitude comparator `a < b` is an adder-like path. Compare against a constant
  when you can, and avoid comparing wide counters every cycle.
- Shifters: a variable barrel shifter is log2(n) mux stages; limit shift range or shift in
  fixed steps if the spec allows.
- Saturation and rounding: write them explicitly; do not rely on width truncation.
- Division and square root: iterative or multi-cycle blocks with a start/done handshake; never an
  unconstrained `/` in single-cycle logic unless the divisor is a power of two.
- Use DSP-style operand isolation (zero an unused operand) to cut dynamic power if the unit is idle
  often; see [[rtl/low-power-rtl]].

## Muxing and selection

- Wide mux trees: write as `case` or an array index and let the tool build the structure; a
  priority chain (`if/else if`) is slower than a parallel mux. Use priority only when the
  function is priority.
- One-hot select mux is an AND-OR; faster than encoded select. Consider carrying one-hot selects
  from the control logic.

## FIFOs and buffers

- Synchronous FIFO: pointer width one bit larger than the address (full vs empty by the extra bit),
  or a separate count; registered full and empty flags for timing.
- Asynchronous FIFO: Gray-coded pointers synchronized by two-flop synchronizers, see
  [[rtl/clock-reset-cdc]].
- Use a library memory macro for depth above a few dozen entries; a flop array costs area and
  power.

## Datapath for timing: cheap changes first

1. Move a register across the critical logic (retiming) before touching algorithms.
2. Reduce logic depth: restructure `if` chains, precompute selects, one-hot encodings.
3. Reduce fanout on the critical signal by duplicating the register that drives it (and tell
   the tools not to merge it; see [[synthesis/optimization-playbook]]).
4. Replace a wide arithmetic compare by an incremental or registered flag.
5. Only then change the architecture (more pipeline stages, parallel units).

## Related pages

[[rtl/handshakes-and-interfaces]], [[rtl/arithmetic-architectures]], [[rtl/coding-guidelines]], [[rtl/optimization-for-ppa]], [[synthesis/optimization-playbook]],
[[debug/timing-debug]].

Source tags `[S:key]` name entries in [[reference/bibliography]]; they are explained in [[start-here]].
