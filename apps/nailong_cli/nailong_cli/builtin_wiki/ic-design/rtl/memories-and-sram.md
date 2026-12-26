# Memories: register files, inferred RAM and SRAM macros

Use when a design contains an array, when synthesis turns a memory into thousands of flops, or when
an SRAM macro is added. Tags are explained in [[start-here]].

## Choose the structure

| Structure | Fits | Cost |
|---|---|---|
| Flop array | small, many ports, asynchronous read, reset needed | largest area and clock power per bit; wide read mux |
| Latch array | small to medium register files when the flow supports latches | smaller than flops; harder timing and test |
| Compiled register file macro | medium, one or two read ports | macro placement and extra views |
| SRAM macro | large, one or two ports, synchronous read | smallest per bit; fixed shapes; halo, power and test work |

The crossover depends on the library: ask the memory compiler for the area of the real size and
compare it with a trial synthesis. As one public reference point, the OpenROAD flow scripts treat
RAMs far above 1024 bits as something that should be a real RAM or a realistic stand-in and not
flops [S:orfsdocs].

An ASIC flow does NOT normally turn an RTL array into an SRAM macro by itself. Design Compiler,
Genus and Yosys build flops and muxes unless the macro is instantiated or a mapping library is
supplied. FPGA tools infer block RAM; do not carry that expectation to an ASIC.

## Write a wrapper, always

Put every memory behind one module with a plain interface (`clk, en, we, wmask, addr, wdata, rdata`).
Inside, select a behavioral model for simulation or the macro for synthesis. Then sizes, vendors and
test logic change in one file.

```
module ram_1rw #(parameter int W = 32, D = 256, localparam int A = $clog2(D))
 (input  logic clk, en, we,
  input  logic [A-1:0] addr,
  input  logic [W-1:0] wdata,
  output logic [W-1:0] rdata);
  logic [W-1:0] mem [D];
  always_ff @(posedge clk)
    if (en) begin
      if (we) mem[addr] <= wdata;
      else    rdata     <= mem[addr];
    end
endmodule
```

## Decide these before writing the user of the memory

1. Read latency. Synchronous read gives data one cycle after the address. A pipeline written for an
   asynchronous read breaks when a macro replaces the array: plan the extra stage at the start.
2. Read during write to the same address: old data, new data, or undefined. A common RTL pattern (a
   nonblocking write and a registered read in the same block) gives OLD data. Many macros give
   undefined data. Yosys adds logic to keep the simulated behaviour when the hardware primitive
   differs [S:yosysmem]; a hand-instantiated macro gets no such help. If the user needs new data,
   add a bypass: compare the registered addresses and select the registered write data.
3. `rdata` when `en` is low: held or undefined. Read the macro datasheet.
4. Write mask width. Byte enables are common, bit enables cost area.
5. Contents after power-up: undefined. There is no reset of an SRAM. Initialize by a state machine,
   or keep a valid bit per entry in flops. `initial` and `$readmemh` do not exist in silicon.
6. Two clocks: simultaneous access to one address from two clocks has no guaranteed result. Protect
   it with a FIFO protocol, see [[rtl/clock-reset-cdc]].

## Fewer ports with banks

Ports are expensive: prefer banking. Two single-port banks selected by the low address bit serve two
sequential accesses per cycle. State what happens on a bank conflict (stall one side) and test it.
For 2 reads and 1 write with small depth, duplicate a 1R1W memory and write both copies.

## Macro views and where they go

| View | Used by |
|---|---|
| Verilog model | simulation, gate-level simulation |
| Liberty (`.lib`/`.db`), one per corner | synthesis, timing, power |
| LEF | floorplan, place and route |
| GDS or OASIS | final merge, DRC, LVS |
| CDL or SPICE | LVS |
| Test model | scan and memory BIST |

A missing view shows late: no Liberty gives an unresolved reference in synthesis, no LEF stops the
floorplan, no GDS leaves an empty box in the final layout. Check all views and all corners before
synthesis.

## Physical and test points

- Place macros at the edges with pins facing the logic, leave halos and routing channels, align
  power straps: [[physical/floorplanning]].
- A macro has a long clock-to-output delay and a large setup time. Register the outputs if the budget
  allows it, and keep logic between a macro output and the next flop short.
- Large macros need memory BIST, and a bypass so that scan can test the logic around them:
  [[dft/scan-and-atpg]].
- SRAM often dominates area. In one published 16x16 accelerator the SRAMs took 67 percent of the
  area and the multiplier array 11 percent [S:genc2021gemmini]. Optimize memory sizes first.

## Checks

- Synthesis report: flop count close to what you expect. A jump of `depth * width` flops means a
  memory became flops.
- Simulate with a model that returns X on read-during-write and before the first write.
- Test: write then read every address with address-dependent data; back-to-back write and read of
  the same address; every mask bit; first and last address; bank conflicts.
- Equivalence checking treats macros as black boxes: compare their pins and simulate the contents.

## Related pages

[[rtl/coding-guidelines]], [[rtl/riscv-core-design]], [[rtl/systolic-arrays]],
[[physical/hierarchical-and-tiled-design]], [[reference/file-formats]].
