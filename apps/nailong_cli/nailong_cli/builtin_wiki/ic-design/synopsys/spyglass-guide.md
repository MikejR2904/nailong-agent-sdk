# Synopsys SpyGlass guide: lint, CDC, reset, power and constraints checks

SpyGlass is the static RTL analysis suite (also VC SpyGlass in newer packaging). It reads RTL and
optional constraints (SDC) and power intent, and runs rule sets ("goals") that produce a violation
database. Command and goal names vary by version; confirm with the product documentation [R].

## Typical goals (methodologies)

| Goal | Checks |
|---|---|
| Lint / RTL sign-off lint | coding style, synthesizability, width, latches, FSM, naming, X risks |
| CDC (clock-domain crossing) | structural crossings, synchronizer recognition, reconvergence, glitch, handshake and FIFO protocol checks |
| Reset | reset-tree and reset-domain crossing, async reset usage, missing reset |
| Constraints (SDC) | SDC quality: missing clocks, unconstrained, conflicting exceptions |
| Low power | UPF consistency, isolation, retention, level shifter structures |
| DFT readiness | scan-related rules (clocks, resets, latches, test points), coverage estimate |
| Timing / physical hints | early timing and congestion hints, "RTL estimates" |

## Flow

1. Project: file list, top module, `-define`, include dirs, libraries/black-box lists; SDC for CDC
   and constraints goals; UPF for low-power goals.
2. Pick the policy (rule set) and goal; run in batch: `spyglass -project p.prj -batch -goals
   lint/lint_rtl` (or a Tcl-based run) [R].
3. Read the report: by severity, rule, and file. Use the GUI or text reports.
4. Waive intentionally (in waiver files with reasons) and rerun.
5. Gate the regression: no new unwaived errors.

## Reading CDC results

- Categories: unsynchronized crossing, multi-bit crossing without a protocol, combinational logic in
  front of a synchronizer, reconvergence, async reset crossing, glitch-prone source, FIFO/
  handshake protocol missing, clock-gating issues. See [[rtl/clock-reset-cdc]].
- "Setup" violations mean the tool does not know your clocks or the domain relationships; give it
  the SDC and clock-group information first, otherwise every crossing looks unsynchronized.
- Structural versus protocol: the tool recognizes synchronizer structures; protocol checks (data
  stability, handshake) require assertions or simulation-assisted checks.

## Practical rules

- Run lint and CDC at every RTL change in CI; treat new violations as test failures.
- Keep waiver files per module with reason, owner, date; review when RTL changes.
- Do not create waivers from a blanket regex on a rule; target an instance.
- Run the same methodology on the netlist for structural CDC (post-synthesis can reveal
  synchronizer damage by optimization).

## Related pages

[[rtl/lint-and-static-checks]], [[rtl/clock-reset-cdc]], [[rtl/low-power-rtl]], [[flow/checklists]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
