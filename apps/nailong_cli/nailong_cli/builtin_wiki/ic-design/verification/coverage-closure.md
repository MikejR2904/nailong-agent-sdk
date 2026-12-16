# Coverage and closure: code coverage, functional coverage, merging, holes, exclusions

Coverage measures what the tests exercised. High coverage with weak checking is meaningless;
passing tests with low coverage mean the design is unverified. Use both.

## Kinds of coverage

| Kind | What it counts | Strength | Limit |
|---|---|---|---|
| Line / statement | executed lines | cheap, finds dead code | says nothing of values |
| Branch | each if/case arm taken | finds untested decisions | not combinations |
| Condition / expression | sub-term values in a decision | finer than branch | cost in simulation speed |
| FSM | states and arcs visited | shows unreachable states | transitions only |
| Toggle | signals toggled 0->1 and 1->0 | finds stuck signals, power/GLS use | not function |
| Assertion | assertion pass counts and cover properties | proves checks exercised | needs good covers |
| Functional | user-defined covergroups, crosses | ties to the spec, the real closure measure | only as good as the model |

## Collecting

- VCS: compile with `-cm line+cond+fsm+tgl+branch+assert` and run with `-cm_dir` / `-cm_name` to
  name databases; report with `urg -dir <db>.vdb` (HTML and text) [R]; open the GUI in Verdi
  coverage.
- Xcelium: `xrun -coverage all` (or `-covoverwrite`, `-covfile`), the database is a `cov_work`
  directory; analyze with IMC (`imc`) and merge with `imc -execcmd "merge ..."` [R].
- Confirm the database is non-empty and the expected hierarchy is instrumented; use include and
  exclude scoping so only the design (not the testbench or IP) counts.
- Use a coverage configuration file to exclude testbench modules and third-party IP.

## Merging

- Run each test with its own coverage database name (test name + seed). Merge all databases for the
  regression; only the merged result reflects closure.
- Merge with the same tool version and the same design version; a changed RTL invalidates old
  databases for changed modules (tools warn of mismatch).
- Keep per-test data to rank tests: a test that adds no new coverage can be dropped from the
  nightly set (test ranking).

## Functional coverage

```systemverilog
covergroup cg_burst @(posedge clk iff valid);
  cp_len:   coverpoint len  { bins one={1}; bins small={[2:4]}; bins big={[5:16]}; illegal_bins bad={0}; }
  cp_type:  coverpoint kind { bins rd={READ}; bins wr={WRITE}; }
  x_len_kind: cross cp_len, cp_type;
endgroup
```

- Derive coverpoints from the verification plan, not from what the test already does.
- Cross only what matters; a cross of five wide coverpoints explodes. Use `ignore_bins` for
  impossible combinations with a written reason.
- Sample on a valid condition (`iff`), not every clock.
- Cover reset, interface corner cases, error injection, backpressure, back-to-back and idle
  traffic, mode transitions, configuration combinations.

## Closing holes

1. List uncovered items by module and rank by risk.
2. For each hole decide: (a) unreachable (dead code, impossible by design) -> exclude with reason;
   (b) reachable but untested -> add a directed test or a sequence constraint;
   (c) reachable but random cannot hit it -> add constraints, weights, or a directed sequence;
   (d) reveals a design bug (unreachable state that should be reachable) -> raise a bug.
3. Prove unreachability with formal (a cover property returns unreachable) before excluding when
   cheap.
4. Re-merge and track the trend. If random coverage plateaus, stop adding seeds and change the
   stimulus.

## Exclusions

Document each: item, tool exclusion file entry, reason, reviewer. Keep exclusion files in version
control and re-review when the RTL changes (an exclusion on a line that moved can hide a new
hole). Do not exclude whole modules to reach a number.

## Toggle coverage in particular

- Needed for power and GLS use; low toggle in a bus bit can mean the bit is stuck or unused.
- Exclude constants and tied-off signals; do not chase 100 percent on reset-driven or
  configuration-static bits.

## What coverage cannot tell you

Checking quality, missing features in the plan, and behaviour in the unspecified. Close with
bug-rate trend, code review of the checker and an independent reviewer on the plan.

## Related pages

[[verification/strategy]], [[verification/uvm-guide]], [[synopsys/vcs-guide]],
[[cadence/xcelium-guide]], [[verification/formal-verification]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
