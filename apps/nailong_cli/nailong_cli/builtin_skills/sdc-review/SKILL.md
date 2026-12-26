---
name: sdc-review
description: Review SDC timing constraints against the RTL for missing clocks, unconstrained paths, wrong exceptions and unsafe multicycle or false paths
argument-hint: <sdc file> [rtl folder or top module]
allowed-tools: read_file grep glob wiki_search wiki_read run_command
---
Review these constraints: $ARGUMENTS

1. Read the SDC file, every file it sources, and the top module's ports. Read the wiki pages
   `synthesis/constraints-sdc` and `rtl/clock-reset-cdc`.
2. Make a table of clocks: name, source port or pin, period, and what in the RTL uses it. Use `grep`
   for clock edges to find clocks and dividers that have no constraint. A name in the SDC that does not
   exist in the design creates no constraint, and often only a warning.
3. Make a table of ports: each input and output with its delay and clock, or "none". Every port without
   a delay needs a reason.
4. Check every exception (false path, multicycle, max delay, clock groups) on its own:
   - What in the RTL or the protocol makes it true? Name the file and line.
   - Is it wider than its reason? A wildcard or a whole clock pair hides real paths.
   - Does a setup multicycle have the matching hold multicycle?
   - Do two exceptions touch the same path, and which one wins in this tool?
   - Is a false path between clocks backed by a synchronizer in the RTL?
5. Check uncertainty, transition, load, driving cell, and generated clocks for divided or gated clocks.
   State the units used by the library, and the period in the same units.
6. If a timing tool is already installed and a netlist exists, run its constraint check with
   `run_command` and quote the counts of unconstrained endpoints. Never install a tool. If there is
   none, give the exact command the user should run and the result to expect.
7. Report: problems that hide a real violation first, then missing constraints, then over-constraints.
   Give for each the line, the reason and the corrected line. Never suggest an exception only to
   remove a violation.
