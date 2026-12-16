# VCS errors and warnings: Error-[URMI], Error-[SE], Error-[IND] and other common messages

VCS prints messages as `Error-[MNEMONIC] Text` or `Warning-[MNEMONIC] Text`, followed by the
file and line and a hint. The mnemonic is the key for search and for the user guide. Confidence:
`[V]` confirmed in a public source, `[R]` recalled; the text and mnemonic can differ in other
releases. First read the whole message block, because the lines after the title name the exact
object and the fix.

## How to debug a VCS compile failure

1. Fix the FIRST `Error-[` in `comp.log`. Later errors are often consequences.
2. Read the file and line given and the hint lines.
3. If the message mentions a module, port, package or macro, check that the file defining it is on
   the file list, in the right order, with the right `+incdir+` and `+define+`.
4. Re-run the compile only (no run) for fast turnaround.

## Messages

| Mnemonic and text | Tag | Typical cause | Fix |
|---|---|---|---|
| `Error-[URMI] Unresolved modules` | V | an instantiated module has no definition in the compile set; vendor simulation library missing; `` `include `` lines pointing to files VCS cannot find | add the defining file to the file list; add `-y`/`-v`/`+libext+`; add the IP simulation models; fix include paths |
| `Error-[ICPD_INIT] Illegal combination of drivers` | V | a signal has both a continuous or port driver and a procedural initializer (for example `logic x = 0;` plus a driver) | remove the initializer or the extra driver; some flows add the elaboration option `-ignore initializer_driver_checks` for third-party IP |
| `Error-[SE] Syntax error` | R | invalid syntax at or just before the marked token: missing semicolon, unmatched `end`, SystemVerilog keyword with no `-sverilog`, a reserved word used as an identifier | read the line before the marked token; add `-sverilog`; rename the identifier |
| `Error-[IND] Identifier not declared` | R | misspelled or undeclared signal; missing import; macro not defined; `default_nettype none` exposing a typo | declare it, fix the spelling, import the package, define the macro |
| `Error-[SFCOR] Source file cannot be opened for reading` | R | wrong path in the file list or in an include | fix the path, working directory or environment variable |
| `Error-[TFIPC] Too few instance port connections` | R | an instance leaves ports unconnected without `.port()` | connect or explicitly leave `()` |
| `Error-[UPIMI-E] Undefined port in module instantiation` | R | named connection uses a port that the module does not have | match names with the module definition |
| `Warning-[PCWM-W] Port connection width mismatch` | R | port and signal widths differ | fix widths; do not ignore, it truncates or extends silently |
| `Error-[XMRE] Cross-module resolution error` | R | hierarchical reference cannot be resolved | check the path; module not elaborated; remove hierarchical reference from RTL |
| `Error-[IBLHS-NV]` / illegal left-hand side | R | assigning a net procedurally or a variable with a continuous assign | declare the signal as `logic` or `reg`/`wire` consistently |
| `Warning-[LCA_FEATURES_ENABLED]` | R | a limited-availability feature is on | informational; confirm you intended it |

## Runtime messages

| Message | Meaning | Fix |
|---|---|---|
| `$finish called from file ..., line ...` | normal end by `$finish`; read the preceding lines for what the test reported | none |
| `Fatal: ... ` from `$fatal` or `UVM_FATAL` | the testbench stopped itself on a fatal check | read the message and the first error before it |
| `Segmentation fault` | simulator or DPI crash; stack overflow from deep recursion; huge arrays | run with fewer options, save a minimal repro, check DPI and large memories, check `ulimit -s` |
| Simulation hangs, time not advancing | zero-delay feedback or a `forever` without delay | `ucli`, `Ctrl-C`, `where`; see [[debug/simulation-debug]] |
| `Error-[ICA]`/assertion fired | check text names the failing assertion | see [[verification/assertions-sva]] |

## Elaboration problems

- `Unresolved modules` listed at the end of elaboration: collect the full list; they usually share
  one missing library.
- Port mismatch between a testbench and DUT after RTL change: regenerate the instantiation.
- Two definitions of the same module (duplicate file in the list, two versions on the path): remove
  one; message names both files.
- Package order: `Error-[` complaining a package is not found means it is compiled later than its
  first use.

## Useful switches while debugging messages

`+vcs+lic+wait` / `-licqueue` (license wait), `-notice` (show informational messages), `-verbose`
(more compile detail), `-sverilog` check, `-debug_access+all` for runtime debug [R].

## Related pages

[[synopsys/vcs-guide]], [[debug/simulation-debug]], [[rtl/coding-guidelines]],
[[reference/symptom-index]].
