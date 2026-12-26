# Verification log: wiki claims checked against books and papers

Each row is a claim the wiki makes, the source checked, how deep the check went (the evidence level
from [[reference/bibliography]]) and the result. "Corrected" means the wiki said something the source
does not support and the page was changed. "Added" means the source had a rule the wiki lacked.
Claims not listed here have not been checked against a book or paper, only against tool behaviour or
experience, and carry the tags described in [[start-here]].

## Confirmed

| Claim in the wiki | Source | Level | Result |
|---|---|---|---|
| Use nonblocking assignments for sequential logic and blocking for combinational logic | `cummings2000` guidelines 1 and 3 | full | confirmed |
| Do not mix blocking and nonblocking in one `always` block; do not assign a variable from more than one `always` block | `cummings2000` guidelines 5 and 6 | full | confirmed |
| Combinational blocks need complete sensitivity lists (use `always_comb` or `@*`) | `cummings2000` sensitivity-list section | full | confirmed |
| Async FIFO pointers are one bit wider than the address; empty when all bits equal; full when only the top bit differs (binary) | `cummings2002fifo` sections 2.2 and 5 | full | confirmed |
| Pointers cross domains as Gray code through two synchronizer flops because only one bit changes | `cummings2002fifo` section 5.1 | full | confirmed |
| Empty is generated in the read domain, full in the write domain | `cummings2002fifo` section 5 | full | confirmed |
| The two domains use separate resets and orderly reset removal matters | `cummings2002fifo` section 5.5 | full | confirmed |
| A loop cannot be pipelined by retiming: retiming preserves function and the register count on every cycle | `leiserson1991` corollary on cycles and abstract | full | confirmed |
| ABC is built on And-Inverter Graphs with rewriting, SAT, sequential synthesis, retiming and verification | `brayton2010abc` abstract and introduction | full | confirmed |
| Brent-Kung has 2*log2(N)-1 stages and fanout 2; Sklansky has log2(N) stages with fanout doubling per level; Kogge-Stone has log2(N) stages, fanout 2, many long wires, more cells and power, and is widely used in 32 and 64-bit high-performance adders | `weste2010` chapter 11 section 11.2.2; table in `harris2004`, `cornell4740` | full | confirmed |
| Multi-operand sums use carry-save adders (X + Y + Z = S + 2C) and one final carry-propagate adder | `weste2010` section 11.2.4 | full | confirmed |
| A prescaled (segmented) counter runs at the speed of a small counter; up/down counters need a shadow register | `weste2010` section 11.5.2 | full | confirmed |
| A Gray-coded counter crossing a clock domain lets the synchronizer see the current or previous value; Gray-coded states save power for consecutive state moves | `weste2010` section 11.7.3 | full | confirmed |
| Equality compares with XNOR plus a ones detector; magnitude compares via subtraction flags | `weste2010` section 11.4 | full | confirmed |
| Global placement is analytic and uses a density penalty; Nesterov's method is used by ePlace/RePlAce | `lu2015eplace`, `cheng2019replace` | full | confirmed |
| OpenROAD uses RePlAce for mixed-size placement and targets a no-human, 24-hour flow | `ajayi2019openroad` | full | confirmed |

## Corrected

| What the wiki said | What the source says | Page changed |
|---|---|---|
| A FIFO may use "a safe non-power-of-two Gray sequence" | Useful Gray counters have power-of-two lengths; an even non-power-of-two length is possible but its conversions are not simple; no odd length exists (`cummings2002fifo` section 3.2) | [[rtl/clock-reset-cdc]] |
| FIFO flags "may report full or empty a cycle late, never early" | Full and empty are asserted exactly when the condition occurs and removed late (pessimistic removal); late removal is safe, early removal is not (`cummings2002fifo` section 5.4) | [[rtl/clock-reset-cdc]] |

## Added because the source had it and the wiki did not

- Use nonblocking assignments for latches and for blocks that mix sequential and combinational
  logic (`cummings2000` guidelines 2 and 4): [[rtl/coding-guidelines]].
- With Gray pointers the full test is not a plain compare of the extra-bit pointers; the top two
  bits must differ and the rest be equal (`cummings2002fifo` section 5.2): [[rtl/clock-reset-cdc]].
- Adder, carry-save, comparator, counter and shifter trade-offs: [[rtl/arithmetic-architectures]].
- The cycle-invariance theorem behind "do not pipeline a loop", and c-slowing:
  [[rtl/fsm-and-datapath]].
- Research methods and how to judge them: [[reference/research-optimizations]].

## Checked only at excerpt level (treat as leads)

| Claim | Source | What was seen |
|---|---|---|
| Reset removal is the hard part of asynchronous resets; a two-flop reset synchronizer releases in about two clock edges | `cummings2002reset` | search excerpts of the paper |
| MTBF has the form exp(t_r/tau) / (T_w * f_clk * f_data) and grows exponentially with resolution time | `ginosar2011` | the paper's host was unreachable; the form was seen in a lecture deck and the abstract states MTBF can be calculated; constants not checked |
| Some multi-stage MTBF models overestimate the margin | `ginosar2014` | search excerpt |
| PDR/IC3 proves properties without unrolling the transition relation | `bradley2011` | abstract |
| Clock skew can be optimized as a design variable | `fishburn1990` | bibliographic record and abstract |
| DREAMPlace speeds global placement about 40 times with a GPU | `dreamplace2019` | abstract-level pages |
| Reinforcement-learning macro placement is contested | `cheng2023macro` | the authors' slide deck; the other side's paper was not read |

## December 2026 additions

| Claim | Source | What was seen |
|---|---|---|
| Rules for `x0`, `JALR`, `SLTIU`, shifts, misaligned targets, division and remainder | `riscvisa` | the normative sentences in the manual's source |
| The list of formal checks and what each one tests | `riscvformal` | procedure page |
| The handshake rules and the two lost-beat bugs | `gisselquist2021axi` | the article; not compared with the AXI specification |
| Yosys keeps simulated read-during-write behaviour by adding logic | `yosysmem` | documentation page |
| Mutation with Yosys, equivalent mutants removed by formal methods | `mcydocs` | start page only |
| Flow variables, defaults and output files | `orfsdocs` | documentation; the flow was not run |
| Area shares and the comparison of array styles with 256 PEs | `genc2021gemmini` | paper sections III and IV |
| Agent failure shares in RTL to GDS | `deng2026rtl2gds` | results and lessons sections; one design only |
| Bug localisation by module and by statement | `li2026triptych` | abstract and results section |
| Faults missed by accepted checks | `park2026fips` | abstract and measurement section |
| Share of passing designs that need more evidence | `zhang2026veriscope` | abstract and results; a model made the judgement |
| Task-level contract instead of equivalence | `arnold2026beyond` | abstract only |

Checked by calculation: the skid buffer logic in [[rtl/handshakes-and-interfaces]] (3,000 random stall
patterns), and the cycle count and accumulator width in [[rtl/systolic-arrays]] (300 random shapes).
These were Python models. No RTL on the new pages was simulated or synthesized, because no EDA tool
was installed on the machine where they were written.

## Found by the design test and not yet confirmed

- A live model that used this wiki wrote an SDC with `set_clock_groups -asynchronous` and a
  `set_max_delay` on the same pointer crossing, following the earlier wording of
  [[rtl/clock-reset-cdc]]. In PrimeTime-style tools the group acts like a false path that overrides
  max-delay. The pages now warn about this and tag it `[R]`; it needs a check against the STA tool
  documentation by someone with access, because no public source was read for it.

## Not verified in this pass

- Textbook-standard timing and power relations used across the wiki (setup and hold slack
  expressions, dynamic power proportional to activity, capacitance, voltage squared and frequency,
  Elmore wire delay, repeaters): these are standard and appear in the cited textbooks, but the
  chapters were not read here.
- Fault coverage and test coverage definitions in [[reference/glossary]] and [[dft/scan-and-atpg]]: the
  search found the book's structure (`bushnell2000`) but not the definitions; confirm in the book.
- Antenna-effect and low-power cell rules, clock tree construction details, scan insertion practice:
  `kahng2022`, `bhasker2009` and `bushnell2000` were seen only as tables of contents.
- Every tool command, flag and message ID: those are covered by the `[V]` and `[R]` tags, not by
  books and papers.

## Related pages

[[reference/bibliography]], [[reference/research-optimizations]], [[start-here]].
