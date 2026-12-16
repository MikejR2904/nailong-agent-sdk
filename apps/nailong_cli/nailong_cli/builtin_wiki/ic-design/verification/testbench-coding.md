# Testbench coding: race-free SystemVerilog, self-checking and reproducible

## Structure of a simple self-checking testbench

```systemverilog
`timescale 1ns/1ps
module tb;
  logic clk = 0, rst_n = 0;
  always #5 clk = ~clk;                    // 100 MHz, generated once, in one place

  logic [7:0] din, dout; logic valid_in, valid_out;
  dut u_dut (.clk, .rst_n, .din, .valid_in, .dout, .valid_out);

  // clocking block: sample and drive away from the active edge
  clocking cb @(posedge clk);
    default input #1step output #1;
    output din, valid_in;
    input  dout, valid_out;
  endclocking

  initial begin
    cb.valid_in <= 0; cb.din <= '0;
    repeat (4) @(cb);  rst_n = 1;
    // stimulus ...
    $finish;
  end
  // watchdog
  initial begin #1ms; $fatal(1, "timeout: no completion within 1 ms"); end
endmodule
```

## Avoiding races

- Drive DUT inputs with nonblocking assignments or through a clocking block, not blocking
  assignments at the clock edge, so the DUT samples the old value consistently.
- Sample DUT outputs just before the edge (the clocking block default `input #1step`) or after
  the active region, never in the same delta as the change.
- One driver per signal. Two processes driving the same `logic` with procedural assignments
  produce a last-writer-wins race; use `wire` with real multiple drivers only for tri-state.
- Generate each clock in one place. Derive related clocks with a fixed ratio from a single
  source; never `always @(posedge clk) clk2 <= ~clk2` for asynchronous domain tests.
- Do not use `#0` delays. Do not use `$random` without a seed.
- Beware `always @(a or b)` hand sensitivity in models: use `always_comb`.

## Self-checking

- The testbench computes expected results independently (reference model, scoreboard queue) and
  compares automatically. Fail with `$error`/`$fatal` and a message naming the test, the time and
  the expected and actual values. A passing test prints a single clear PASS line the regression
  script can grep.
- Return a non-zero exit status or print a unique FAIL marker so scripts do not guess. Make sure
  the pass condition cannot be reached if the testbench never ran the checks (count checks and
  assert the count is nonzero at the end).
- Check the absence of unexpected outputs too: at end of test, queues empty, no spurious valid.
- Initialize all testbench signals; X inputs hide bugs and cause pessimistic X propagation.

## Randomization

- Seed every run and print the seed at the start. Simulators: `+ntb_random_seed=<n>` (VCS),
  `-seed <n>` (Xcelium) [R].
- Use constraints in `class` objects with `rand` fields and `randomize() with {...}`; check the
  return value of every `randomize()`: failure means contradictory constraints and silently
  leaves fields unchanged: `if (!obj.randomize()) $fatal(1, "randomize failed");`.
- Bias with `dist`; keep the legal space wide enough to hit corner cases; cover it (see
  [[verification/coverage-closure]]).
- Do not change constraints from test to test without coverage evidence; use test-specific
  constraints through inheritance.

## Reset and initialization

- Apply reset for several cycles, with clocks running; check the DUT outputs during and just after
  reset against the specification.
- Randomize reset timing in some tests: assert reset in the middle of a transaction and
  check the DUT recovers.
- Test X behaviour deliberately for gate-level or power-aware runs.

## Timeouts and hangs

- Every wait for an event or response needs a timeout: `wait (done); ` alone can hang forever.
  Use `fork ... join_any` with a timeout, or an assertion with `##[1:N]`.
- A global watchdog that prints state (what the testbench was waiting for) beats a silent hang
  the regression kills after hours.

## Output and logging

- Consistent message format with severity and time; avoid thousands of `$display` lines per run
  (slow simulation and unreadable logs). Use verbosity levels or UVM reporting.
- Dump waveforms only as needed (a full-chip FSDB for a random regression is huge): dump on failure
  by re-running the seed with dumping on. See [[synopsys/verdi-guide]], [[cadence/xcelium-guide]].
- Print the final summary: test name, seed, checks passed, errors, coverage hits.

## Reusability and quality

- Interface instances connect DUT and testbench; use `modport` or clocking blocks.
- Keep BFMs/drivers independent of tests; keep tests short and readable.
- Use packages for shared types and parameters.
- Keep simulation-only code (class libraries, `$` system tasks) out of the synthesizable
  directories; separate file lists.
- Review the testbench like RTL: a bug in the checker is as bad as one in the design.

## Common testbench bugs

- Comparing against the DUT's own output.
- Checks only on the happy path; no negative tests.
- Test finishes early on the first event without waiting for the last response.
- The scoreboard drops items under back-pressure.
- Using `==` on values that include X (comparison yields X and the `if` is false): use `===`/`!==`
  for exact compares, or check `$isunknown`.
- A `fork` without `join` ends the test while threads still run.

## Related pages

[[verification/strategy]], [[verification/uvm-guide]], [[verification/assertions-sva]],
[[debug/simulation-debug]], [[synopsys/vcs-guide]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
