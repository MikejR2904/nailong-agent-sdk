---
name: rtl-review
description: Review Verilog or SystemVerilog for functional, reset, width, handshake, memory and clock-crossing bugs, and give each finding with its line, the failing case and a test that shows it
argument-hint: <file, folder or module name>
allowed-tools: read_file grep glob wiki_search wiki_read run_command
---
Review this RTL: $ARGUMENTS

1. Find the files with `glob` and read them in full, with the packages and headers they use and the
   specification if there is one. If no specification exists, write down in three to six lines what
   you take the block to do, and mark it as your assumption.
2. Read the wiki pages that match the block: `rtl/coding-guidelines` always, then
   `rtl/handshakes-and-interfaces`, `rtl/memories-and-sram`, `rtl/riscv-core-design`,
   `rtl/systolic-arrays` or `rtl/clock-reset-cdc` as they apply. If they are missing, say that
   `/wiki install ic-design` installs them, and continue.
3. Go through the code once for each question, not once for all:
   - Assignment: blocking or nonblocking in the right place, latches, more than one driver.
   - Width and sign: truncation, unsigned operand in a signed expression, counter range.
   - Reset: every control flop has a reset value, and outputs are safe during reset.
   - State machines: every state has an exit, illegal states, output on the last cycle.
   - Handshake: payload stable while stalled, transfer only on valid and ready, no deadlock.
   - Memory: read latency, read during write, contents before the first write.
   - Clock crossing: every signal that comes from another clock.
   - Boundaries: first, last, full, empty, zero length, back to back, stall on the last beat.
4. For a suspect signal, use `grep` to list every place that drives or reads it before you decide.
   Do not rely on memory of the file.
5. For each finding, work through a concrete case cycle by cycle. If you cannot name inputs that give a
   wrong output, call it a question and not a bug.
6. If a lint tool or simulator is already installed, use it with `run_command` on a copy and quote the
   line. Never install one. If there is none, say that nothing was simulated.
7. Report findings by severity: file and line, what goes wrong, the input sequence, the fix, and the
   assertion or test that would catch it. Then list what you did not check. Do not edit the RTL
   unless the user asked for changes.
