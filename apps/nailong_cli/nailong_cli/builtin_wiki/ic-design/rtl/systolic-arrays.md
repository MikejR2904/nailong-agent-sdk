# Systolic arrays and matrix accelerators

Use when designing a multiply-accumulate array for matrix products or neural networks, or when its
results are wrong or its utilization is low. Tags are explained in [[start-here]].

## Choose the dataflow

| Dataflow | Stays in the PE | Moves | Fits |
|---|---|---|---|
| Output stationary | partial sum | inputs and weights | long inner dimension; few partial-sum transfers |
| Weight stationary | weight | inputs and partial sums | the same weights used for many inputs |
| Input stationary | input | weights and partial sums | the same inputs used with many weights |

Write the loop nest first and mark which index is spatial (rows, columns) and which is time. Most
wrong designs come from a missing or doubled skew that this step would have shown.

## Output-stationary array, exact timing

For C = A x B with A of size N x K and B of size K x M on N rows and M columns:

- Row i of A enters from the left delayed by i cycles. Column j of B enters from the top delayed by
  j cycles.
- PE(i,j) multiplies A[i][k] and B[k][j] in cycle i + j + k, counting from 0.
- The last product is formed in cycle N + M + K - 3, so all sums are complete after
  N + M + K - 2 cycles, plus the pipeline stages inside the PE, plus the time to unload.

This count was checked for this wiki with a cycle model against direct matrix products for 300
random shapes. Example: a 4 x 4 x 4 product completes in 10 cycles.

Utilization of one isolated product is K / (N + M + K - 2). Start the next product behind the last
one instead of draining the array: then the skew is paid once.

## Number widths

- Signed W x W product: 2W bits.
- Sum of K products: 2W + ceil(log2(K)) bits never overflows. Examples: W=8, K=256 needs 24 bits;
  W=8, K=100 needs 23 bits.
- Sign-extend before adding. A single unsigned operand turns the whole SystemVerilog expression
  unsigned.
- Decide where rounding and saturation happen (once, at the output) and give the reference model the
  same rule. A mismatch of 1 in the last bit is nearly always the rounding rule.

## Pipeline registers: per PE or per group

Registers between all PEs give a fast clock and cost area and power. Combining PEs into an adder
tree does the opposite. In one published comparison with 256 PEs, the fully pipelined array reached
2.7 times the frequency, with 1.8 times the area and 3.0 times the power of the adder-tree version
[S:genc2021gemmini]. Pick from the required throughput; do not assume the systolic form is better.

## Memory decides the result

- Bandwidth: an N x M output-stationary array reads N + M operands every cycle. Bank the buffers so
  that each row and column has its own port: [[rtl/memories-and-sram]].
- Area: in the same published design with a 16 x 16 array, the SRAMs took 67.1 percent of the area
  and the array 11.3 percent [S:genc2021gemmini].
- Double-buffer inputs and outputs so that loading overlaps computing.
- Report end-to-end cycles that include load and unload. "Peak MACs per second" hides the memory.

## Control

- Move `valid`, `first` and `last` through the array with the data, with the same skew. A central
  counter that broadcasts `clear` to all PEs is wrong for a skewed array and is a long net.
- `first` loads the product into the accumulator instead of adding, so no separate clear cycle.
- Stall: gate the whole array with one enable, or make the array free-running with buffers sized for
  the beats in flight. A stall that reaches only some rows breaks the skew.
- Isolate operands of idle PEs or skip zeros to save power: [[rtl/low-power-rtl]].

## Verification

1. A reference model in Python or C with the same widths and rounding.
2. Identity matrix: shows index and skew errors directly. One-hot inputs: a single nonzero A[i][k]
   and B[k][j] must affect only C[i][j].
3. Extreme values: all most negative (largest positive sum), all most positive, alternating signs.
4. Shapes: K=1, N=1, M=1, non-square, two products back to back with different K.
5. Random stalls on every port.
6. Assertions: `first` reaches PE(i,j) i+j cycles after PE(0,0); no accumulator overflow.

Random data alone is weak here: it finds a wrong result and does not show where. Identity and one-hot
tests locate the error.

## Physical implementation

- The array is regular and its nets are short if placement keeps the grid. Harden one PE or one row
  and repeat it when the array is large: [[physical/hierarchical-and-tiled-design]].
- Watch the edges: buffers to the first row and column, and result collection, hold the long nets.
- All PEs switch together: check dynamic voltage drop early,
  [[physical/power-integrity-and-signoff]].

## Related pages

[[rtl/arithmetic-architectures]], [[rtl/handshakes-and-interfaces]], [[rtl/optimization-for-ppa]],
[[verification/strategy]].
