---
name: timing-debug
description: Diagnose setup or hold violations from a timing report, find the dominant cause and choose the cheapest fix at the right stage
argument-hint: <timing report file>
allowed-tools: read_file grep glob wiki_search wiki_read
---
Diagnose the timing in: $ARGUMENTS

1. Read the report header first: tool, stage (after synthesis, placement, clock tree or routing),
   corner, mode, setup or hold, clock and units. If the stage or the corner is not in the report, say
   so, because the right fix depends on it.
2. Read the wiki pages `debug/timing-debug` and `physical/timing-closure`, and
   `synthesis/optimization-playbook` for setup.
3. Decide whether the path is real before you fix it: does the exception list cover it, are the two
   clocks related, can this path carry data in one cycle in the RTL?
4. Group the failing paths by start and end register, clock pair and shared cells. Give the number of
   endpoints and the worst slack of each group. One cause usually explains most of them.
5. For the worst path of each group, split the time and show that the parts add up to the reported
   slack: launch clock, clock-to-output, cell delay, net delay, setup or hold, skew and uncertainty.
6. Name the dominant cause: too many logic levels, high fanout, long wire, weak or slow cell, skew,
   late macro output, or a wrong constraint. Quote the lines that show it.
7. Give up to three fixes, cheapest first, each with the expected gain in time units taken from the
   report, its cost, and the stage where it belongs. For hold, look at skew before adding buffers.
   Do not propose to relax the clock or to add an exception as a fix, unless step 3 proved that the
   path is not real.
8. End with the one experiment to run next and the number that would confirm or reject the diagnosis.
