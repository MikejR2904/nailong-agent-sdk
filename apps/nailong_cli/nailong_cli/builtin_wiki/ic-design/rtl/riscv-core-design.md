# RISC-V cores: pipeline design, instruction pitfalls and verification

Use when writing, changing or debugging a small RISC-V core. The unprivileged ISA manual is the
authority; the rules below tagged with it were checked against its text. Tags: [[start-here]].

## Settle the contract first

Write down: base ISA and extensions, reset PC, behaviour on misaligned access and illegal
instructions, whether traps and CSRs exist, memory interface and its latency, and how a test ends.
Most "bugs" found late are missing entries in this list.

## Five-stage pipeline checklist

| Topic | Rule |
|---|---|
| Forwarding | The newest older instruction wins: check EX/MEM before MEM/WB. Never forward from `x0`. Forward only if the older instruction writes a register. |
| Load-use | A load followed at once by a user of its result stalls one cycle: hold PC and IF/ID, put a bubble in ID/EX. |
| Store data | The store's `rs2` needs forwarding too. This is often forgotten. |
| Taken branch | Kill the younger instructions already fetched. Killing means clear valid AND write enables. |
| Branch during stall | Decide the priority. A flush normally beats a stall, but a branch that is itself stalled must not redirect. |
| Register file | Written and read in the same cycle: write-through bypass inside the file, or one more forwarding path. |
| Memory wait | A stalled MEM stage stalls everything behind it; the completed older instruction must write back once only. |
| Valid bit | Carry a valid bit with every stage. State changes only if valid. |

## Instruction semantics that are often wrong

- `x0` reads as zero whatever was written [S:riscvisa].
- `JALR` clears the lowest bit of the computed target [S:riscvisa].
- `SLTIU` sign-extends the immediate first and then compares as unsigned [S:riscvisa].
- `ANDI`, `ORI`, `XORI` sign-extend their immediate [S:riscvisa].
- Register shifts use only the low 5 bits of `rs2` in RV32 [S:riscvisa].
- A load to `x0` still performs the access and can still raise an exception [S:riscvisa].
- An instruction-address-misaligned exception belongs to the branch or jump, and only if it is taken
  [S:riscvisa].
- Division by zero does not trap: the quotient is all ones, the remainder is the dividend
  [S:riscvisa].
- Signed overflow, most negative value divided by -1: the quotient is the dividend, the remainder is
  zero [S:riscvisa].
- `REM` takes the sign of the dividend [S:riscvisa]. `MULHSU` is signed `rs1` times unsigned `rs2`
  [S:riscvisa].
- `LB`/`LH` sign-extend, `LBU`/`LHU` do not; stores must drive the right byte strobes.
- In SystemVerilog, `>>>` on an unsigned operand is a logical shift. Use `$signed(a) >>> n`, and keep
  the whole expression signed: one unsigned operand makes the expression unsigned.
- Branch and jump immediates are scrambled in the encoding. Test each bit of each immediate format.

## Verification, cheapest first

1. Directed tests per instruction, with the edge values 0, 1, -1, most negative, most positive.
2. Hazard tests: each producer type followed by each consumer type at distance 1, 2 and 3, for `rs1`
   and `rs2`, with and without a memory stall.
3. The public `riscv-tests` and architecture tests for the implemented extensions [R].
4. Lockstep comparison with an instruction-set simulator: at each retired instruction compare PC,
   destination register, value, and memory address and data. The first difference is near the bug;
   a wrong final signature is not.
5. Constrained-random programs in lockstep, with random memory latency.
6. Formal, below.

A core that passes ISA tests with single-cycle memory is not verified: most hazard bugs need stalls.

## Formal checking with riscv-formal

The core exposes a retirement trace, RVFI. A wrapper and a `checks.cfg` file generate bounded checks
that run with SymbiYosys [S:riscvformal]:

| Check | Finds |
|---|---|
| instruction checks, one per instruction | wrong result, wrong PC, wrong memory access |
| `pc_fwd`, `pc_bwd` | lost, repeated or wrongly redirected instructions |
| `reg` | a value read differs from the last value written, the typical forwarding bug |
| `causal` | an instruction retires before the one it depends on |
| `liveness` | the core freezes |
| `unique` | an instruction retires twice |
| `cover` | how many cycles the interesting states need, so that you can set the depths |

Points that decide whether a pass means anything:

- The checks are bounded. A depth below pipeline length plus stalls passes with nothing tested. Use
  the cover results to set it.
- RVFI must report what the core DID. If it is computed by a second copy of the decode logic, a
  decode bug can appear in both and stay hidden.
- Plant a bug (remove one forwarding path) and confirm that `reg` fails before you trust the pass:
  [[verification/proving-checks-can-fail]].

## Timing and area

- Usual critical paths: forwarding mux to ALU to branch decision to PC; load data alignment to
  forwarding; stall logic to every enable. Moving the branch decision costs cycles, so report CPI
  with frequency.
- The register file is a large share of a small core. RV32E has 16 registers.
- Compare cores by time per program (cycles times period) and energy per program, never by frequency
  alone.

## Related pages

[[rtl/fsm-and-datapath]], [[rtl/memories-and-sram]], [[rtl/arithmetic-architectures]],
[[verification/formal-verification]], [[debug/simulation-debug]].
