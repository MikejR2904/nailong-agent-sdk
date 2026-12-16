# Arithmetic architectures: adders, multi-operand sums, comparators, counters and shifters

What a synthesis tool chooses for `+`, `<`, `==`, counters and shifts, what each choice costs, and
what to write in RTL to steer it. Facts here come from a textbook datapath chapter and two lecture
decks listed in [[reference/bibliography]]; the tool-side behaviour is described in
[[synthesis/optimization-playbook]].

## Adders

A carry-propagate adder (CPA) forms the sum of two N-bit words. The families differ in how fast
the carry reaches the top bit and what that costs in cells, fanout and wires.

| Adder | Delay (levels) | Cells | Max fanout | Wiring | Use |
|---|---|---|---|---|---|
| Ripple carry | N-1 | N-1 full adders | 2 | minimal | very short words, or off the critical path |
| Carry skip / carry select / carry increment | about sqrt(N) scale | modest | moderate | moderate | small and medium N where a prefix tree is too large; carry increment is about 2N - sqrt(2N) cells and sqrt(2N) levels |
| Brent-Kung prefix | 2*log2(N) - 1 | fewest of the trees, about 2N - log2(N) - 2 | 2 | least of the trees | area- or power-limited wide adders with relaxed timing |
| Sklansky prefix | log2(N) | about (N/2)*log2(N) | doubles each level, up to N/2 | moderate | fast but needs buffering or sizing of high-fanout nodes |
| Kogge-Stone prefix | log2(N) | about N*log2(N) - N + 1 | 2 | many long wires between stages | the fastest regular tree; widely used in high-performance 32 and 64-bit adders, at the cost of wiring and power |

[S:weste2010] [S:harris2004] [S:cornell4740]

The ideal tree adder would have log2(N) levels, fanout never above 2 and at most one wiring track
between rows. Each basic tree approaches the ideal but gives up one of the three: Brent-Kung gives
up logic levels, Sklansky gives up fanout, Kogge-Stone gives up wiring tracks [S:weste2010].

Practical consequences:

- Do not hand-build an adder from gates. Write `a + b` and give the tool a realistic clock; it
  picks from this family (DesignWare in Synopsys, the datapath engine in Genus). Check what it
  chose (`report_resources` in Design Compiler) when an adder is critical [R].
- A wide adder on the critical path is mostly a wiring problem at advanced nodes. If a
  Kogge-Stone-like result fails timing after placement, look at wire delay and congestion before
  restructuring logic ([[physical/placement]]).
- For small words the textbook advice is not to forget carry-select and carry-skip adders
  [S:cornell4740]; tools consider them too.
- Subtraction is addition of the inverted operand with a carry in; sign and overflow flags come
  from the top carries. Use one expression for `a - b` and its comparison so the tool shares the
  carry chain [S:weste2010].

## Adding more than two operands

Chaining k - 1 carry-propagate adders for k operands is slow and large. A row of full adders in
parallel turns three N-bit words into a sum word and a carry word with `X + Y + Z = S + 2C`; this
is the carry-save (3:2) adder, and its outputs stay in redundant form with no carry propagation.
Rows of them reduce many operands to two words, which one final CPA adds [S:weste2010].

In RTL: write the multi-operand sum as one expression (`a + b + c + d`), not as registered
partial sums, so the tool can build the carry-save tree. Multiplier partial-product reduction and
multiply-accumulate rely on the same structure.

## Comparators

- Equality is cheaper and faster than magnitude: XNOR each bit pair and combine with a ones
  detector (an AND tree) [S:weste2010].
- Magnitude comparison (`<`, `>`) is a subtraction: it takes its answer from the carry and the zero
  flag of `a - b`, so it costs an adder's delay [S:weste2010].
- Compare against a constant when you can; compare a counter to a terminal value one cycle early
  and register the flag ([[rtl/fsm-and-datapath]]).

## Counters

- A plain binary counter's speed is limited by its incrementer. A prescaled (segmented) counter
  splits the word: a small fast low segment counts every cycle and its terminal-count output enables
  the upper segment, which therefore has many cycles to compute. With enough segments the whole
  counter runs at the speed of a 1 or 2-bit counter [S:weste2010].
- Prescaling does not directly work for up/down counters, because the upper segment may have only one
  cycle to react when the direction changes; a shadow register holding the previous value fixes it
  [S:weste2010].
- Ring and Johnson counters and LFSRs give cheap sequences where the count value itself is not
  needed.
- Gray codes (one bit changes per step) have two uses here: a state machine that moves through
  consecutive states toggles fewer bits (less power), and a counter that must cross clock domains
  is Gray coded so the receiving synchronizer sees the current or the previous value, never a
  mixture [S:weste2010]. See [[rtl/clock-reset-cdc]].

## Shifters

A logarithmic shifter uses log2(N) levels of 2:1 multiplexers (the first shifts by N/2, then N/4,
down to 1), so it needs no decoder. Barrel and funnel shifters are the other organizations; when
only rotates are needed a barrel shifter is simpler [S:weste2010]. A variable shift of a wide
word is a deep mux network: limit the range or the width if the specification allows, and register
the shift amount.

## Related pages

[[rtl/fsm-and-datapath]], [[rtl/optimization-for-ppa]], [[synthesis/optimization-playbook]],
[[reference/research-optimizations]], [[reference/bibliography]].
