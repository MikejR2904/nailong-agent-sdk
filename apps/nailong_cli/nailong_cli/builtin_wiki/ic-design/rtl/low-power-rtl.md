# Low-power RTL: clock gating, operand isolation, power domains and UPF basics

Power = dynamic (switching + short-circuit) + leakage. Dynamic power is roughly activity x
capacitance x voltage squared x frequency, so reduce activity first, then voltage and frequency.
Decide the power strategy in the architecture; RTL tricks recover only part of it.

## Reduce switching activity in RTL

- Clock gating: stop the clock to registers that do not change. Write an enable on the register
  (`if (en) q <= d;`) and let the synthesis tool convert enables into integrated clock-gating
  cells (Design Compiler: `compile_ultra -gate_clock` or `set_clock_gating_style`; Genus:
  `set_db lp_insert_clock_gating true` [R]). Writing the enable explicitly gives the tool the
  information; wrapping logic by hand on the clock path does not.
- Check gating results: report the clock-gating fraction (`report_clock_gating`), the gated flops
  count, and the enable timing (the enable must arrive before the clock edge at the gate, see
  clock-gating checks in [[debug/timing-debug]]).
- Operand isolation: when a datapath unit is idle, hold its inputs steady (AND them with the
  enable) so its internal nodes do not toggle. Do it when the unit is large (multiplier) and
  idle often; it costs a few gates and may add delay.
- Data gating and bus encoding: avoid toggling wide buses when valid is low; hold data instead of
  driving zeros. Gray or one-hot encodings reduce transitions for counters and state.
- Memory enables: gate read/write enables so a memory does not read when not needed; use
  memory macros with deep-sleep modes where the architecture allows.
- Avoid glitching logic feeding high-fanout nets: register before the fanout.
- Avoid unnecessary resets on wide datapath registers (extra reset buffers, toggling).
- Multi-bit flop banking is a physical optimization (see [[synthesis/optimization-playbook]]).

## Leakage reduction

- Multi-Vt libraries: the tool swaps cells off the critical path to high-Vt for lower leakage;
  give it timing slack to work with.
- Power gating (MTCMOS): switch off a block that is idle for long periods; needs isolation,
  retention, always-on supplies and a power-controller sequence: see below.
- Minimize always-on logic: keep the wake-up controller tiny.

## Power domains and intent

When a design has more than one supply or switchable region, the intent is written in UPF
(IEEE 1801) or CPF (Cadence), separate from RTL:

- Power domains (`create_power_domain`), supply nets and sets, power switches, supply states.
- Isolation cells (`set_isolation`): clamp a switched-off domain's outputs at a safe value so
  powered-on logic does not see X.
- Level shifters (`set_level_shifter`): when voltage differs between domains.
- Retention (`set_retention`): flops that hold state across power-down, with save and restore
  controls.
- Always-on buffers for control signals routed through a powered-off region.

Flow rules:

1. Write RTL to be power-aware: a clean boundary per domain, control signals from an always-on
   controller, no shared logic spanning domains.
2. Read UPF at simulation (UPF-aware simulation: VCS with `-upf`, Xcelium with `-lps`/low-power
   simulation [R]) to model power-down X propagation and isolation behaviour.
3. Run static low-power checks (VC LP, Conformal Low Power) before synthesis and after: missing
   isolation, wrong polarity, missing level shifter, retention not covered, always-on paths.
4. Synthesis and place-and-route read the same UPF; low-power cells are inserted or mapped from
   it. Check the final netlist with the same checker plus netlist power-structure checks.
5. Sequences: power-up and power-down order (isolate, then save, then switch; reverse on wake) are
   verified in simulation and with assertions.

## Verification of low-power behaviour

- Power-state coverage: cover every legal power-state transition; assert illegal ones never occur.
- X propagation: after power-down, outputs of the off domain become X in simulation; isolation must
  clamp them before they reach on-domain logic. A testbench that does not model the off state
  proves nothing.
- Retention test: write a pattern, power down, wake, read back.
- Isolation enable sequencing: isolate before power-off and release after power-on stable.

## Common pitfalls

- Clock gate enable has a combinational path that glitches: use a latch-based ICG, never AND.
- Gating hides a bug: a register that should have been enabled stays stale. Check functional
  equivalence with gating on and off.
- Isolation clamp value wrong (clamp to 1 on an active-low enable).
- UPF written against RTL hierarchy that changed: instance names no longer match.
- Retention flops missing for state that must persist (counters, configuration).
- Missing level shifters across a voltage boundary: caught late as a signoff failure.

## Related pages

[[physical/low-power-implementation]], [[rtl/optimization-for-ppa]], [[synthesis/optimization-playbook]],
[[synopsys/spyglass-guide]], [[cadence/conformal-guide]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
