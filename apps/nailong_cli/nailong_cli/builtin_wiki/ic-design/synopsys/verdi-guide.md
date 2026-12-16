# Synopsys Verdi guide: opening designs and waveforms, tracing, schematics, assertion and X debug

Verdi is the debug environment for RTL and gate-level simulation: source browser (nTrace),
waveform (nWave), schematic (nSchema), FSM viewer (nState), assertion browser, coverage and
compare tools. Command spellings below are common usage; confirm in `verdi -help` [R].

## Opening

```
verdi -f filelist.f -top tb -sv -ssf wave.fsdb &
verdi -dbdir simv.daidir -ssf wave.fsdb &        # with VCS -kdb (KDB flow)
```

- `-ssf <file>`: simulation result (FSDB or VCD). `-f`: source list. `-dbdir`: the KDB produced
  by `vcs -kdb`, preferred because it holds the compiled design and needs no recompile in Verdi.
- Match the Verdi version to the simulator that wrote the FSDB; mismatches give "FSDB version"
  errors.
- Recompiling with `-sv` and the same defines is necessary if not using KDB; differing defines give
  a design view that disagrees with the simulated one.

## Dumping what you need

- At simulation: `$fsdbDumpfile("wave.fsdb"); $fsdbDumpvars(0, tb);` or `$fsdbDumpvars(2, tb.u_dut)`
  for 2 levels; `$fsdbDumpvars(0, tb, "+mda")` for memories and arrays; `$fsdbDumpSVA` for
  assertions; `$fsdbDumpon/$fsdbDumpoff` to limit time ranges [R].
- Large regressions: do not dump. Re-run a failing seed with dumping, see
  [[debug/simulation-debug]].
- `fsdbreport` extracts values to text for scripts; `fsdb2vcd` converts [R].

## Core debug actions

- Load source, select a signal, and add to waveform. Use the "trace driver" and "trace load"
  functions to find where a value came from and where it goes (nTrace); in the waveform use the
  same to follow the cause to its source in time.
- Active annotation: show signal values in the source at the cursor time.
- Schematic: see the structural path between signals; useful on netlists.
- Value change navigation: jump to the previous/next change of a signal; find a value or edge.
- Compare waveforms (nCompare / Waveform compare) between a passing and a failing run to find
  the first divergence.
- X-trace: find the first X on a path and trace its origin; many sessions are "where did this X
  come from".
- FSM view (nState) shows state transitions from the FSDB.
- Assertions: the assertion browser lists passes/fails with attempts; drill to the start time of
  a failing attempt, see [[verification/assertions-sva]].
- Power-aware debug (UPF): shows domain states and supply values for low-power simulations.

## Workflow for a failure

1. Open at the failure time. Add the failing signal and its direct inputs.
2. Trace drivers backward until you find the first bad value.
3. Check the same signals at the previous clock edge (registered values).
4. Check reset, clock, enables at that time.
5. Save the signal list (`File -> Save Signal`) for the next run.

## Tips

- Radix and enum names: define a state radix to show state names.
- Bus grouping and virtual buses combine bits.
- Use bookmarks and markers for the failure, first deviation and cause.
- Colour-code clocks, resets, inputs and outputs.
- For gate-level: use hierarchy filters, the schematic, and annotate timing check violations.

## Common problems

| Symptom | Cause | Fix |
|---|---|---|
| Signals missing in waveform | not dumped (scope/depth) or optimized away (no `-debug_access`) | dump deeper; compile with debug access |
| "FSDB file version" or cannot open | Verdi older than the writer | use a newer Verdi |
| Source shows different code than simulated | different defines or file versions in Verdi | use KDB or the same list and defines |
| No drivers found | design not compiled in Verdi (missing `-f`) or signal is a testbench class member | load the list; class members are not signals |
| Huge FSDB | full dump | scope dump, time window |

## Related pages

[[synopsys/vcs-guide]], [[debug/simulation-debug]], [[cadence/xcelium-guide]] (SimVision, Indago).

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
