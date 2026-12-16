# Synopsys VCS guide: compile, elaborate, run, debug access, coverage, UVM

VCS compiles Verilog/SystemVerilog/VHDL to an executable (`simv`). Flags below are the
commonly used ones; confirm against `vcs -help` and the release notes of the installed version.
Entries tagged [R] were not re-confirmed in a public source.

## Two-step flow (most common)

```
vcs -full64 -sverilog -timescale=1ns/1ps -f filelist.f -top tb \
    -debug_access+all -kdb -lca -l comp.log -o simv
./simv +ntb_random_seed=1 +UVM_TESTNAME=my_test -l sim.log
```

- `-full64`: 64-bit tool. `-sverilog`: enable SystemVerilog (needed for `.sv` features unless
  the file extension implies it). `-timescale`: default timescale for files without one.
  `-top tb`: set the top module explicitly. `-o simv`: executable name. `-l`: compile log.
- `-f filelist.f`: file list with one source per line, `+incdir+<dir>`, `+define+<NAME>`, `-y <dir>
  +libext+.v` for library search, `-v <file>` for library file. Keep one list in compile order:
  packages first, then interfaces, then modules, then the top.
- `-debug_access+all` (or narrower `+r+w+cbk`) enables waveform and interactive debug access to
  signals [R]; without it signals are optimized away and a waveform dump or `force` fails. It
  slows simulation: use it for debug runs, and a narrower setting for regressions.
- `-kdb` builds the Verdi Knowledge Database so Verdi can open source and schematics straight
  from the simulation database; `-lca` enables limited-customer-availability features required
  by some options [R].
- `-R` runs the executable right after compile. `-gui` opens the simulator GUI/Verdi interactive.
- `-ucli`: interactive command-line interface (`run`, `stop`, `force`, `where`, `dump`).
- `-j<n>`: parallel compile/elaboration threads [R]. `-fgp` fine-grained parallel simulation
  [R], `-partcomp` partition compile for large designs [R].
- `-licqueue` or `+vcs+lic+wait` waits for a license instead of failing [R].
- `-assert svaext` or `-assert enable_diag` for assertion diagnostics [R].

## Multi-step flow (analysis then elaboration)

```
vlogan -full64 -sverilog +v2k -f rtl.f -l vlogan.log
vhdlan -full64 -f vhdl.f
vcs -full64 top_tb -l elab.log
```

Used in large and mixed-language projects: files are analyzed once into a work library
(`synopsys_sim.setup` maps logical libraries), then elaborated. Re-analyze only changed files.

## Runtime options (`simv`)

| Option | Meaning |
|---|---|
| `+ntb_random_seed=<n>` | seed for `$urandom`/randomize (SystemVerilog) [R] |
| `+ntb_random_seed_automatic` | different seed each run [R] |
| `+UVM_TESTNAME=<test>` `+UVM_VERBOSITY=UVM_HIGH` | UVM test and verbosity |
| `-l sim.log` | simulation log |
| `-ucli -do cmds.tcl` | run commands in UCLI |
| `+vcs+initreg+random` / `+vcs+initreg+0` | initialize regs to random/0 at time zero: exposes uninitialized-state bugs [R] |
| `+vcs+initmem+0` | initialize memories [R] |
| `+notimingcheck` / `+nospecify` | disable timing checks / specify blocks (GLS) [R] |
| `+vcs+finish+<time>` | stop at a simulation time [R] |
| `-cm line+cond+fsm+tgl+branch+assert` | enable coverage (also needed at compile) |

## Waveforms

- Verdi FSDB: `$fsdbDumpfile("wave.fsdb"); $fsdbDumpvars(0, tb);` plus the Verdi PLI linked at
  compile (`-kdb` or `-P $VERDI_HOME/share/PLI/VCS/LINUX64/novas.tab .../pli.a`) [R]. Add
  `$fsdbDumpSVA` for assertion data and `$fsdbDumpMDA` for multi-dimensional arrays [R].
- VPD (DVE) is the older format: `$vcdpluson`, with `-debug_access`.
- Limit scope and depth of dump (`$fsdbDumpvars(2, tb.dut)`) and dump only after a start time to
  keep files manageable. See [[synopsys/verdi-guide]].

## Coverage

- Compile with `-cm line+cond+fsm+tgl+branch+assert -cm_dir cov.vdb`; run each test with
  `-cm_name <test_seed>`; merge with `urg -dir cov1.vdb cov2.vdb -dbname merged` and report with
  `urg -dir merged.vdb -report urgReport` [R]. Details in [[verification/coverage-closure]].

## UVM

- `-ntb_opts uvm-1.2` (or `uvm`) selects the built-in UVM library and compiles it; run with
  `+UVM_TESTNAME`. If the project provides UVM sources, compile the package first and do not also
  pass `-ntb_opts uvm` (duplicate class definitions). See [[verification/uvm-guide]].

## Lint-style warnings during compile

`+lint=all` or specific groups (for example `+lint=TFIPC-L` for too few port connections) turn on
compile-time lint messages [R]. Treat them as input to [[rtl/lint-and-static-checks]].

## Gate-level simulation

`-sdf typ:tb.dut:design.sdf` (or `min`/`max`) annotates SDF at compile; add `+neg_tchk` and
`+sdfverbose` to see annotation statistics; use `-negdelay` for negative delays [R]. See
[[verification/gate-level-simulation]].

## Practical rules

- Always keep `comp.log` and `sim.log`. Search compile logs for `Error-[` and `Warning-[`; count
  warnings by mnemonic.
- Use the same compile options for a regression; changing `-debug_access` or `-cm` flags needs a
  full recompile.
- An old `csrc` directory and `simv.daidir` can cause stale-build surprises: clean and rebuild
  when options or tool version change.
- `-full64` and the tool version must match the Verdi and library versions used for FSDB.

## Related pages

[[synopsys/vcs-errors]], [[synopsys/verdi-guide]], [[debug/simulation-debug]],
[[verification/testbench-coding]], [[cadence/xcelium-guide]] (equivalent flow), [[reference/command-map]].
