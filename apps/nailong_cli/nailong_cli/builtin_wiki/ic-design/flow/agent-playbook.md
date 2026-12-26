# Agent playbook: how to work on an IC design task and not fool yourself

Rules for an agent running EDA tools. They exist because EDA flows fail quietly: a tool can finish
with exit code 0 and a useless result.

## Before running anything

1. State the goal in one line and the exit criterion: "RTL passes lint with zero errors and
   waived warnings listed", "WNS >= 0 at the slow corner", "equivalence: all compare points
   equivalent".
2. Find the project's own files first: file lists, SDC, UPF, library setup, makefiles, README, the
   previous run directory. Reuse the existing flow scripts; do not invent a new flow.
3. Record the environment: tool name and version from the log banner, library and PDK versions,
   seed, git commit of the RTL. Without this a result cannot be reproduced.
4. Work in a run directory of your own. Never edit library, PDK or foundry files. Never delete a
   previous run you have not copied results from.

## Reading a log

- The first error is the cause; later errors are usually fallout. Find it by searching for the
  tool's error markers: `Error`, `ERROR`, `Fatal`, `*E,`, `*F,` (Xcelium), `Error-[` (VCS),
  `**ERROR` (Innovus/Genus variants), `Error:` (Synopsys).
- Count warnings by message ID rather than reading them one by one. A short list of IDs with counts
  shows which class dominates (for example 400 `LINK-5` unresolved-reference warnings point to one
  missing file or library, not 400 bugs).
- Exit status and the "completed" line are not evidence. Confirm the outputs exist, are non-empty,
  and are newer than the inputs. Confirm the netlist has no unresolved references and the report
  you rely on was produced by THIS run.
- Do not trust a pass without the check that it tested something. A testbench that compares
  nothing, a coverage run with zero hits and a lint run on zero files all "pass".
- Quote the log line (file and line or the exact message) for every claim in your report.

## Classify every failure before fixing it

| Class | Signs | First action |
|---|---|---|
| Environment | license checkout failed, command not found, permission denied, disk full, module not loaded | stop; report; do not change the design |
| Setup | library not found, search path wrong, wrong top module, missing file in list | fix the setup script |
| Syntax or elaboration | parse error, unresolved module, port mismatch | fix RTL or file list; read [[rtl/coding-guidelines]] |
| Constraint | unconstrained endpoints, no clocks, bad path exceptions | fix SDC; read [[synthesis/constraints-sdc]] |
| Functional | testbench mismatch, assertion fail, equivalence failure | reproduce, minimize, trace; read [[debug/simulation-debug]] |
| Quality of results | negative slack, congestion, area over budget, power over budget | read [[synthesis/optimization-playbook]], [[physical/timing-closure]] |
| Tool crash or internal error | segmentation fault, `internal error`, exception | save the log and a minimal repro; try the previous tool version if available; report |

## Where agents failed in published studies

- Commands that do not fit the tool version, mode or loaded design were the largest group of
  physical-design errors in a commercial RTL-to-GDS study: 31.7 percent of the events
  [S:deng2026rtl2gds]. Before the first use of a command in a session, read the version banner and the
  tool's help for that command. Check that the design state it needs exists.
- In the same study all six failed physical runs had incomplete I/O placement
  [S:deng2026rtl2gds]. After floorplan, count unplaced pins before you continue.
- Late engineering changes (ECO) failed most often [S:deng2026rtl2gds]. Save the database before the
  change, and check timing, DRC and equivalence after it.
- Written guidance helped some models and made others worse [S:deng2026rtl2gds]. A page of this wiki is
  no proof that a command works in your tool: run it and read the result.
- In a study of 130 RTL bugs, agents named the right module with an F1 score of 83 percent and the right
  statements with 54 percent. Tracing where a signal goes was the hardest part [S:li2026triptych].
  So do not trust the first line you suspect. Trace the signal in the waveform back to the first
  wrong value, list every place that reads or drives it (search, do not recall), and confirm with
  a one-line change that the failure moves or disappears.
- Giving agents a correct assertion improved their tests more than telling them the faulty line
  [S:li2026triptych]. Write the violated property first, then the test that violates it.

## Fix discipline

- One change per run when you are diagnosing. Two simultaneous changes hide which one helped.
- Prefer fixing the cause in the source (RTL, SDC, floorplan) over tool switches that hide the
  symptom. Do not turn off a check, raise a message limit, or mark a warning as suppressed just to
  get a clean log. If a waiver is justified, write down the reason, the owner and the scope.
- Do not over-constrain to get a green number: adding false paths or relaxing clock uncertainty
  until slack is positive makes the result meaningless. Each exception needs a physical or
  functional reason, see [[synthesis/constraints-sdc]].
- Keep the old result. After a change, compare the same reports side by side (WNS, TNS, number of
  failing endpoints, area, power, congestion, runtime). A change that improves one and worsens
  another needs a stated tradeoff.
- Stop and report when: the same failure persists after three distinct, reasoned attempts; a fix
  would change the specification or the interface; a fix requires editing something you do not own
  (library, PDK, IP); the result contradicts a cheaper check (for example formal says proven but
  simulation fails: one of the two environments is wrong).

## Verifying your own work

- Re-run the failing step from clean after the fix; do not rely on an incremental state.
- Run the cheaper downstream check that would have caught the issue: after an RTL fix run lint and
  the failing test and the regression subset; after an SDC fix run `check_timing` and compare path
  groups.
- Make sure the fix did not move the problem: open the next stage's sanity report.
- Write the evidence down: command, tool version, log path, the key lines, the before and after
  numbers.

## Reporting format

State: what was asked; what you ran (commands, versions, seeds); what happened (key log lines with
IDs); the root cause class; what you changed and why; the proof it works (before and after);
what is still open or uncertain, and what you did not check. Never claim a check you did not run.

## Common agent mistakes

- Fixing the last error in a cascade instead of the first.
- Declaring done because the run exited 0.
- Changing the testbench to make a test pass when the RTL is wrong, or the reverse without
  looking at the specification.
- Assuming a tool flag exists from another version. Run the command's help.
- Treating a license or environment failure as a design failure and editing RTL.
- Reading a stale report from a previous run directory.
- Comparing two runs with different seeds, libraries, SDC or tool versions and calling the
  difference an improvement.
- Silently dropping a failing test, a failing endpoint or a failing compare point from a report.

## Related pages

[[start-here]], [[flow/overview]], [[flow/checklists]], [[debug/simulation-debug]],
[[debug/synthesis-debug]], [[debug/timing-debug]], [[debug/physical-debug]],
[[reference/symptom-index]], [[verification/proving-checks-can-fail]],
[[reference/openroad-flow-guide]].
