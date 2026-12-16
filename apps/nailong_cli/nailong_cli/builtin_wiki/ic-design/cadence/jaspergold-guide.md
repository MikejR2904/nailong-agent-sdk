# Cadence JasperGold guide: formal property verification flow, results, convergence

JasperGold (`jg`) runs formal apps: Formal Property Verification (FPV), sequential equivalence,
connectivity, register verification, X-propagation, CDC and more. The Tcl flow below is common
usage; confirm commands with `help` in the tool [R]. Concepts are in [[verification/formal-verification]].

## Basic FPV script

```tcl
analyze -sv12 -f rtl.f          ;# parse RTL (and SVA/bind files)
elaborate -top top
clock clk
reset -expression {!rst_n}
assume {rst_n |-> ##1 !flush}   ;# environment constraints, as properties
prove -all
report -summary
```

- `analyze`/`elaborate` as in simulation; check the log for unresolved modules and unsupported
  constructs.
- `clock` and `reset`: identify the clock and reset sequence. A wrong reset setting makes every
  proof meaningless: check that cover properties and counterexamples start from a legal reset.
- `assume` constrains inputs; `assert` are the properties; `cover` scenarios. Properties come from
  SVA bound into the design (`bind`) or the Tcl.
- `prove -all` or `prove -property <name>`; set time limits with `-time_limit`; parallel engines
  via `set_prove_...` [R].

## Result classes

| Status | Meaning | Action |
|---|---|---|
| proven | holds for all inputs and all time (inductively) | done, subject to the assumptions |
| bounded proven | holds up to N cycles | increase depth, add helper lemmas, or accept with agreed depth |
| cex (counterexample, "fired") | a violating input sequence exists | `visualize -violation` and decide: RTL bug or missing assumption |
| unreachable (cover) | the cover can never happen | over-constraint, or dead logic |
| covered | trace found | confirms reachability |
| undetermined | resource limit | see convergence techniques in [[verification/formal-verification]] |

## Useful commands and habits

- `visualize -violation -property <name>`: waveform of the cex; `visualize -witness` for covers.
- `check_assumptions` or a cover on every assumption to verify the environment is not
  contradictory.
- `abstract -init_value` / `abstract -counter` / `memory` abstractions; `assume -env` helper
  invariants; `cut` for signals; `stopat` to free a signal [R].
- Proof grid and regression: run `jg -batch -tcl run.tcl` in CI; export results to a database.
- Coverage analysis: formal coverage tells you which RTL is not exercised by the proven
  properties (cone-of-influence coverage and proof-core).

## Sequential Equivalence Checking (SEC) use

- To verify RTL changes that preserve behaviour (clock gating insertion, retiming at RTL, FSM
  re-encoding): load both versions and compare outputs under the same inputs; the SEC app handles
  state mismatch with invariants.

## Connectivity app

- Input: a spreadsheet of "A connects to B" (with conditions), produced from the specification;
  output: proven or violated per connection. Much faster than simulating top-level connections.

## Common problems

| Symptom | Cause | Fix |
|---|---|---|
| everything proven instantly | assumptions contradictory or reset wrong | cover the assumptions; run covers; check reset |
| cex starts from a nonreset state | `reset` not specified | set reset or add init constraints |
| analysis error: unsupported construct | SystemVerilog not supported in the formal parser | use the supported subset or the tool's `-sv12` flags; rewrite construct |
| memory blows up | large arrays/datapaths | abstract memory/datapath |
| bounded proof only | state space | helper invariants; reduce widths |

## Related pages

[[verification/formal-verification]], [[verification/assertions-sva]], [[synopsys/spyglass-guide]], [[debug/simulation-debug]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
