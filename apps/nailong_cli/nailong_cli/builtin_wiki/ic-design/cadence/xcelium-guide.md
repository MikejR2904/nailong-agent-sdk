# Cadence Xcelium guide: xrun flow, access and waveforms, coverage, UVM, debug

Xcelium Simulator compiles, elaborates and runs Verilog, SystemVerilog, VHDL and mixed designs.
`xrun` is the single front end; the underlying steps are `xmvlog`/`xmvhdl` (parse),
`xmelab` (elaborate) and `xmsim` (run). Flags are common usage; confirm with `xrun -help` [R].

## Single-command flow

```
xrun -64bit -sv -f filelist.f -top tb -timescale 1ns/1ps \
     -access +rwc -linedebug -uvm +UVM_TESTNAME=my_test \
     -svseed 1 -l xrun.log
```

- `-sv`: SystemVerilog. `-f`: argument/file list (supports `-incdir`, `-define`, files). `-top`: top
  module. `-timescale`: default timescale. `-l`: log.
- `-access +rwc`: read, write, connectivity access to signals for waveform probing, `force` and
  debug; without it signals may not be visible. It reduces performance; use `+r` only if enough.
- `-linedebug`: line-level breakpoints/step in the GUI.
- `-uvm`: use the built-in UVM library; `+UVM_TESTNAME`, `+UVM_VERBOSITY=UVM_MEDIUM` as usual.
- `-svseed <n|random>`: random seed for SystemVerilog randomization [R]; print the seed in the log
  for reproduction.
- `-gui`: open SimVision; `-input script.tcl`: run a Tcl script at start (probes, run).
- `-clean`: remove previous compile data (`xcelium.d`) before building; do this after tool or
  option changes.
- `-compile` / `-elaborate`: stop after that phase; useful for quick syntax checks [R].
- `-R`: after elaborate, run the simulation only (re-use the snapshot) [R].

## Waveforms

- SHM (native): in the input Tcl: `database -open waves -shm -default; probe -create -database
  waves tb -all -depth all` and `run`; or in code `$shm_open("waves.shm"); $shm_probe("AS");`.
- FSDB (Verdi): load the Verdi PLI (`-loadpli1 debpli:novas_pli_boot` style) and use `$fsdbDump*`
  calls [R]. See [[synopsys/verdi-guide]].
- VCD as a portable fallback is large and slow.
- Dump selectively; for a failing seed re-run with dumping on, see [[debug/simulation-debug]].

## Coverage

- `-coverage all` (or `-coverage b:e:f:t` for block, expression, FSM, toggle) and `-covoverwrite`
  with `-covfile` for scope control; the database is in `cov_work` [R]. Analyze and merge in IMC
  (`imc`); see [[verification/coverage-closure]].

## Debug tools

- SimVision: waveform and source browser, trace drivers/loads, breakpoints, `probe`.
- Indago: next-generation debug with cause-tracing and root-cause views across UVM, power and
  waveforms.
- Tcl commands at the simulator prompt: `run`, `stop`, `where`, `probe`, `deposit`, `force`,
  `value`, `scope`. Press the interrupt key to break a hang and use `where` to see the stack.

## Message help

`xmhelp <tool> <code>` explains a message code: `xmhelp xmvlog CUVMUR` [V]. The code is the
mnemonic that follows the severity: `*E,CUVMUR`. Cadence also publishes message guides listing every
mnemonic. See [[cadence/xcelium-errors]].

## Message severities

`*N` note, `*W` warning, `*E` error, `*F` fatal; a count of errors causes `xrun` to stop and print a
summary like "Error (*E) or soft error (*SE) occurred during elaboration" [V]. Always find the first
`*E`/`*F`.

## Library and compile order

- Package order and include order matter exactly as for VCS ([[synopsys/vcs-guide]]).
- Use `-y`/`-v` library search or explicit file lists; `-incdir` for includes.
- `cds.lib`/`hdl.var` map logical libraries for mixed-language and multi-library flows.

## Gate-level

`-sdf_file design.sdf` with `-sdf_cmd_file` for scope, `-notimingchecks` to disable timing checks,
`-delay_mode zero|unit|path|distributed`; SDF annotation statistics are in the log [R]. See
[[verification/gate-level-simulation]].

## Practical rules

- Keep one `xrun` argument file per testbench configuration; commit it.
- Make the `-seed` explicit in logs.
- Use `-clean` when behaviour is unexplained after a tool or flag change.
- Compile once, run many: the elaborated snapshot lives in `xcelium.d`; `xrun -R` reruns it with
  different plusargs and seeds without recompiling [R].

## Related pages

[[cadence/xcelium-errors]], [[debug/simulation-debug]], [[verification/uvm-guide]],
[[synopsys/vcs-guide]] (equivalent), [[reference/command-map]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
