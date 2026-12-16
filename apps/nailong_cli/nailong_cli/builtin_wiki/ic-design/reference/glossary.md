# Glossary of IC design and EDA terms

**ASIC**: application-specific integrated circuit. **PPA**: power, performance (timing), area.
**RTL**: register-transfer level description. **GDSII/OASIS**: layout interchange formats.
**PDK**: process design kit from the foundry. **Std cell**: library gate/flop of fixed height.
**Macro**: hard block (memory, IP). **Corner (PVT)**: process, voltage, temperature condition.
**MCMM/MMMC**: multi-corner multi-mode analysis. **Mode**: functional or test operating condition
(constraint set). **Scenario**: mode x corner pair.

**STA**: static timing analysis. **Setup/hold**: data must be stable before/after the capturing clock
edge. **Slack**: margin; negative violates. **WNS/TNS**: worst/total negative slack. **FEP**:
failing endpoint count. **Skew**: clock arrival difference. **Latency/insertion delay**: clock source
to sink. **Uncertainty**: margin for jitter/skew. **OCV/AOCV/POCV/LVF**: on-chip variation models.
**CRPR/CPPR**: removal of common-path pessimism. **SI**: signal integrity (crosstalk).
**Recovery/removal**: setup/hold of asynchronous reset deassertion. **Latch borrowing**: time
borrowing across a transparent latch. **False path**: path that is never timed. **Multicycle path**:
path with more than one cycle to meet timing. **Clock gating check**: setup/hold of the enable at a
gate.

**CDC/RDC**: clock/reset domain crossing. **Metastability**: unresolved flop state. **Synchronizer**:
flop chain that resolves metastability. **Gray code**: counting code with one bit change per step.

**SVA**: SystemVerilog Assertions. **UVM**: Universal Verification Methodology. **Scoreboard**:
checker comparing DUT with a model. **VIP**: verification IP. **Coverage-driven verification**:
random with coverage feedback. **Formal**: exhaustive proof. **LEC**: logic equivalence checking.
**GLS**: gate-level simulation. **SDF**: delay annotation file. **X-pessimism/optimism**: gate vs RTL
unknown handling differences.

**Synthesis**: RTL to gates. **Elaboration**: build the design from parameters and instances.
**Retiming**: moving registers across logic. **Clock gating**: disabling clock to idle registers.
**ICG**: integrated clock-gating cell. **Multi-bit flop**: one cell with several flops. **Vt**:
threshold voltage flavor (HVT, SVT, LVT) trading speed and leakage.

**Floorplan**: die, macros, pins, power. **Utilization**: cell area over placeable area. **Halo/
keepout**: reserved area around a macro. **Congestion**: routing demand over capacity. **Legalization**:
snap to rows/sites without overlap. **CTS**: clock tree synthesis. **NDR**: non-default routing rule.
**Useful skew**: deliberate clock offset. **ECO**: engineering change order. **Antenna**: charge
damage during fabrication on long metal on gates. **DRC/LVS/ERC**: design rule, layout-vs-schematic,
electrical rule checks. **IR drop**: supply voltage drop. **EM**: electromigration. **Decap**:
decoupling capacitance cell. **Tap/endcap**: well-tie and row-end cells. **Fill**: dummy metal.

**DFT**: design for test. **Scan**: shift-register test mode. **ATPG**: automatic test pattern
generation. **BIST/MBIST**: built-in self test. **JTAG**: 1149.1 boundary scan. **OCC**: on-chip clock
controller.

**UPF/CPF**: power-intent formats. **Isolation, level shifter, retention, power switch**: low-power
cells. **Always-on**: supply that stays powered.

**SDC**: constraint format. **SPEF/DSPF**: parasitic formats. **LEF/DEF**: physical library/design
formats. **Liberty (.lib)**: timing/power library. **NDM**: Synopsys library data model. **MMMC**:
Cadence multi-mode multi-corner view setup. **Stylus**: Cadence common UI (`set_db`/`get_db`).

## Related pages

[[start-here]], [[reference/file-formats]].
