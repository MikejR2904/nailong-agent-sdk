# DFT: scan insertion, test modes, ATPG, memory BIST and common rule violations

Design for test makes manufacturing defects observable. Scan turns flops into a shift register in
test mode so ATPG tools can set and observe internal state. Plan DFT with RTL: clocks, resets, latches
and gated clocks must be controllable in test mode.

## Concepts

- Scan chain: flops replaced with scan flops (mux-D with scan-in, scan-enable); chained into one or
  more chains; scan-enable switches between capture (functional) and shift.
- Full scan vs partial scan: aim for full scan for ATPG efficiency.
- Test modes: scan shift, capture (stuck-at, transition/at-speed), memory test mode, IO test (boundary
  scan/JTAG), compression mode.
- Compression (TestMAX XTT, Cadence Modus compression/EDT-like): reduces test data and time; adds
  decompressor and compactor logic.
- Fault models: stuck-at, transition delay, path delay, bridging, cell-aware.
- Coverage numbers: test coverage = detected / (total - untestable); fault coverage includes
  untestables. Quote which.
- Memory BIST (MBIST): self-test controller around SRAMs (march algorithms), repair (redundancy).
- JTAG (IEEE 1149.1) boundary scan for board test and test access; IEEE 1500 for cores.
- On-chip clock controllers (OCC) for at-speed capture with PLL clocks.

## RTL and synthesis preparation

- Every flop must be controllable in test mode: asynchronous resets and set pins must be inactive
  (driven by test-controlled logic: a mux with test-mode override), generated or gated clocks must
  be bypassed by the test clock in shift.
- No combinational loops, no latches that are transparent in test, or add test control.
- Clock gating: enable forced on in test mode (clock-gating cell with test enable pin).
- Bidirectional and tri-state buses controllable.
- Black boxes and memories: wrap with bypass or test logic.
- Avoid gated or divided clocks inside scan chains without test muxes.

## Insertion flow

1. Define test ports (scan in/out, scan enable, test mode, test clock/reset).
2. Specify scan style and chain count/length balance, lockup latches between clock domains.
3. Synthesis with scan-ready flops (`compile_ultra -scan` / Genus `set_db dft_scan_style`), DFT DRC
   (rule check) and chain stitching (`insert_dft`, Genus `connect_scan_chains`).
4. Write the scan description (SCANDEF) for place-and-route so chains are reordered by location; write
   test protocol (STIL) for ATPG.
5. ATPG tool (TestMAX ATPG/TetraMAX, Cadence Modus): generate patterns, report coverage; simulate
   patterns (serial and parallel) with SDF for at-speed.

## DFT DRC (design rule) violations to expect

| Class | Cause | Fix |
|---|---|---|
| Clock not controllable | a flop clock is derived from logic or another flop | add a test clock mux or OCC |
| Reset not controllable | async reset driven by internal logic | gate/bypass in test mode |
| Latch transparent in scan | latch enable not controlled | force closed in test mode |
| Combinational feedback | loop | break or add test control |
| Scan chain broken | wrong polarity, lockup missing, clock domain crossing | add lockup latch; fix chain order |
| Multi-driver / bus contention | tri-state conflicts in shift | disable drivers in test |
| Capture-ability X sources | uninitialized memories, black boxes, analog | mask X, bypass |

## Debug

- Simulate a scan shift test first: serial shift of a pattern through each chain and read back.
- Chain test (flush): `0011` pattern through chains; mismatches show broken chains or hold problems.
- Hold violations on scan paths: shift paths are short; fix with hold buffering or lockup latches
  in physical design; verify at all corners.
- Pattern mismatches in simulation: usually X sources, timing in parallel vs serial mode, or
  constraints missing in test mode.
- Low coverage: list untestable faults and classify (unused logic, redundant, constants, black
  boxes) before adding test points.

## Interaction with other stages

- Equivalence checking: constrain scan enable to 0 and test mode off ([[synthesis/netlist-verification]]).
- Placement: scan reordering ([[physical/placement]]); missing scan DEF triggers messages like
  `IMPSP-9099` in Innovus [V].
- Timing: scan shift mode and capture mode are separate modes/scenarios in STA.
- Power: scan shifting toggles many flops; plan power (IR drop in test mode) and clock/shift
  frequency.

## Related pages

[[synthesis/synthesis-guide]], [[physical/placement]], [[cadence/innovus-errors]], [[flow/checklists]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
