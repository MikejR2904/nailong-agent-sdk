# IC design wiki

A built-in wiki pack of 70 linked pages that an agent consults while doing digital IC design with
Synopsys and Cadence tools: the RTL-to-GDSII flow, how to write and verify RTL, how to run each tool,
what its messages mean and how to debug, and how to optimize timing, area and power. It ships in
`apps/nailong_cli/nailong_cli/builtin_wiki/ic-design/` and is installed into a project's wiki on request.

## Use it

```
/wiki packs                  list the packs that ship with the CLI
/wiki install ic-design      write the pages into .nailong/wiki
/ic-design-help <message or question>
/rtl-review <file or folder>          find bugs in RTL, each with a failing case
/sdc-review <sdc file>                check constraints against the RTL
/timing-debug <report>                find the dominant cause of violations
/check-the-checks <test or claim>     prove with planted faults that a check can fail
```

`/wiki install` creates pages that are missing, leaves matching pages alone, updates a page this pack
wrote earlier that nobody has edited, and keeps (and names) any page that differs because someone
changed it. Run it again after upgrading the CLI to pick up changed pages. The agent then reads the
pages with `wiki_search` and `wiki_read` like any other page; the `ic-design-help` skill is the
procedure: search the exact message ID, read the errors page first, answer with the confidence tag of
each fact and name the pages used. Page names follow the wiki's rules (lowercase, at most two folders).

## What is in it

| Folder | Pages |
|---|---|
| `start-here`, `flow/` | entry page, flow overview with handoffs, agent playbook, stage checklists |
| `rtl/` | coding guidelines, FSM and datapath, clocks/resets/CDC, lint, low-power RTL, RTL optimization for PPA, handshakes and interfaces, memories and SRAM, RISC-V cores, systolic arrays |
| `verification/` | strategy, testbench coding, UVM, SVA, coverage closure, formal, gate-level simulation, proving that checks can fail |
| `debug/` | simulation, synthesis, timing and physical debug playbooks |
| `synopsys/` | VCS, Verdi, Design Compiler, PrimeTime, Formality, ICC2/Fusion Compiler, SpyGlass; an errors page for VCS, DC, PrimeTime and ICC2 |
| `cadence/` | Xcelium, Genus, Innovus, Conformal, JasperGold, Tempus/Voltus/Quantus; an errors page for Xcelium, Genus and Innovus |
| `synthesis/`, `dft/` | SDC, synthesis guide, netlist verification, optimization playbook, scan and ATPG |
| `physical/` | floorplanning, placement, CTS, routing and SI, timing closure, power integrity and signoff, low-power implementation, hierarchical and tiled design |
| `reference/` | symptom index, command map across vendors and open source, file formats, rules of thumb, glossary, open-source flow, OpenROAD flow guide |

## How sure each fact is

Vendor manuals and message references are behind logins, so the pack cannot copy them. Each message
ID, command or flag that matters carries a tag. `[V]` means the wording or behaviour was confirmed in
a public source when the pack was written (a vendor forum, a course page, a published checklist).
`[R]` means it was recalled from experience and must be confirmed with the tool's own help before it
is relied on. Untagged text is method that does not depend on a release. The tool-message pages list
only IDs that were confirmed, describe the others by symptom, and say how to look any ID up in the
tool (`man <ID>` in Innovus, `xmhelp <tool> <code>` in Xcelium).

Confirmed message IDs in the pack: DC `LINK-5`, `UID-341`, `UID-58`, `UID-993`; Genus `CDFG-360`,
`-361`, `-372`, `-472`, `-485`, `-500`, `-508`, `-771`, `-772`, `CDFG2G-622`, `ELABUTL-123` to
`-132`, `GLO-12`, `-13`, `-32`, `-34`, `-45`, `VLOGPT-28`, `-37`, `-650`, `LBR-436`; Innovus
`IMPVL-209`, `-375`, `-902`, `IMPSP-9099`, `IMPCCOPT-4082`, `IMPSYC-2`, `IMPOPT-7118`; VCS `URMI`,
`ICPD_INIT`; Xcelium `CUVHNF`, `CUVWSI`, `UNSRFA`, `ERRIPR`.

## Checked against books and papers

Foundational claims were compared with sources whose text could be read (`reference/bibliography`
says how much of each was read; `reference/verification-log` is the claim-by-claim record).
Read in full: Cummings on nonblocking assignments and on asynchronous FIFO design, Leiserson and
Saxe on retiming, the ABC paper, RePlAce, the ePlace dissertation, the OpenROAD paper, the datapath
chapter of Weste and Harris, and two adder lecture decks. Only excerpts or tables of contents were
available for Ginosar's synchronizer tutorial, Cummings' reset paper, Bradley's IC3 paper, Fishburn's
clock-skew paper, DREAMPlace, the RL macro-placement assessment, and the Kahng, Bhasker and Bushnell
books; claims resting on them say so.

The check found two errors in the first version of the pack, now corrected: it allowed a "non-power-of-
two Gray sequence" for an async FIFO (the paper says useful Gray counters are power-of-two) and
worded the flag rule so that it read as asserting flags late (the paper asserts on time and removes
late). It also found rules the pack lacked (nonblocking assignments for latches, the exact Gray-pointer
full test) and a page of adder, counter and comparator trade-offs, now `rtl/arithmetic-architectures`.
`reference/research-optimizations` adds methods from papers (electrostatic and GPU placement, the
contested RL macro-placement results, AIG-based synthesis, retiming, useful skew, PDR) with a checklist
for judging new claims.

## Design test

No EDA tool is installed on the development machine (and none was installed for this test), so a
design could not be simulated or synthesized. Instead, the same live model (Qwen 3.7 Flash through
OpenRouter) got the same task, a 16-deep 8-bit dual-clock asynchronous FIFO with RTL, SVA, SDC and a
verification plan, once without the wiki and once told to consult it, and the two answers were read by
hand against the Cummings rules.

- Without the wiki the design computed `full` and `empty` from the other domain's raw binary pointer
  (an unsynchronized multi-bit crossing; the synchronizers it built went unused), used a wrong full
  test, had port-name and function syntax errors, invalid SVA (`disable (...)`, `implies`), an SDC
  with a Vivado property, false paths together with max-delay, and claimed the design "eliminates
  metastability".
- With the wiki the structure matched the papers: extra-bit Gray pointers, two-flop synchronizers in
  the right domains, flags generated in the owning domain and registered, `default_nettype none`,
  separate rationale and sources, valid SVA and an SDC bounded with `set_max_delay -datapath_only`.
  The design still had functional bugs: the pointer update chain lagged by one stage, the memory write
  was a bare `assign`, the full expression was wrong although its comment stated the rule correctly,
  and one shared reset was used instead of two synchronized ones.
- The test also exposed a weakness in the pack itself: the model copied `set_clock_groups
  -asynchronous` plus `set_max_delay` on one crossing from the pack's earlier wording, which can leave
  the max-delay ignored. The pages now warn and tag it `[R]`; it needs confirmation by someone with
  the STA tool.

This is one task, one model and one run per condition, scored by reading, so it shows that the wiki
moves a model toward correct CDC structure and valid constraints; it does not show that the resulting
design works. The same comparison with DeepSeek produced answers the CLI did not capture in full and
was not scored. A simulator-backed test is the next step.

## Limits

- Digital synthesizable design only; analog, mixed-signal and FPGA flows are not covered.
- Command syntax is current-ish common usage and differs between releases; the pages say so.
- Numbers in `reference/rules-of-thumb` are starting points. A project's own methodology overrides them.
- The pack is checked by the test suite for structure (names, size, links, reachability), for source
  tags that name real bibliography entries with a stated evidence level, and for retrieval of the
  confirmed message IDs. It has not been reviewed line by line by someone with a Synopsys or Cadence
  licence; treat `[R]` items accordingly.

## Extending it

Add or edit a Markdown page under `builtin_wiki/ic-design/<folder>/<name>.md`: the first line is a
`# Title` (it becomes the index line), at most 20,000 characters, links as `[[folder/page]]`, ASCII
only, every page reachable from `start-here`, and a confidence tag only where the page says what the
tags mean or links to `start-here`. `apps/nailong_cli/tests/test_wiki_packs.py` enforces these and
checks that each confirmed ID finds its page. A new pack is a new folder under `builtin_wiki/`.
