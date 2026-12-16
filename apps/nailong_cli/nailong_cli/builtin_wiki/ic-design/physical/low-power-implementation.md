# Low-power implementation: UPF through floorplan, placement, CTS, route and signoff

Power intent (UPF/CPF) defines domains, supplies, isolation, retention, level shifting and switches.
Implementation tools read it, build the supply network, insert or map the low-power cells, and
check structure. See [[rtl/low-power-rtl]] for RTL-side design.

## Inputs

UPF (IEEE 1801) consistent with the netlist hierarchy; libraries with power views (always-on,
switch, isolation, level shifter, retention flop cells); PG connection rules; multi-voltage corners
(each supply state combination).

## Flow

1. Read UPF with the netlist (`load_upf`); check for name mismatches against the hierarchy.
2. Floorplan: place power domains as regions (voltage areas) with their own rows and PG; place power
   switches (ring or column style) and always-on buffers; keep always-on routing channels.
3. Placement: isolation/level shifters near domain boundaries per rule; retention cells within their
   domains; always-on buffering for feedthrough nets.
4. CTS: domain-aware (clock tree crosses domains; gating cells placed in always-on or switchable
   domain as intended).
5. Route: PG routing per domain, switch daisy-chain/enable routing, decap.
6. Verification: low-power static checks (VC LP, Conformal LP) on the final netlist; MV-aware STA
   with multiple supply corners; IR drop with switch resistance and in-rush current analysis; low-
   power simulation of power-up/down.

## Structural rules

| Cell | Rule |
|---|---|
| Isolation | between a switched-off source domain and an on destination; clamp value correct; enable always-on |
| Level shifter | wherever voltages differ; direction (low to high / high to low) matches |
| Retention flop | state must persist; save/restore controls sequenced; retention supply always on |
| Always-on buffer | on nets crossing an off domain: powered from always-on supply |
| Power switch | enough switches for rush current and IR; daisy-chain turn-on to limit in-rush |

## Verification checklist

- Every domain crossing has the right cell (static check); no missing isolation or level shifters.
- All legal power states reachable and checked; sequences (isolate -> save -> power off; power on ->
  restore -> release isolation) verified.
- STA over each supply state combination (MV corners); level-shifter timing and isolation enable paths.
- IR drop and switch in-rush analysis per domain.
- LVS with PG netlist: supply nets named consistently.

## Common errors

| Symptom | Cause | Fix |
|---|---|---|
| UPF read errors (object not found) | UPF names do not match netlist hierarchy after synthesis | use the post-synthesis UPF or regenerate; keep hierarchy names stable |
| Missing isolation after synthesis | strategies not applied to all ports | fix `set_isolation` scope; check tool report |
| Voltage-area placement fails | too little area, domain shape unfit | resize regions; check utilization per domain |
| PG pins unconnected in LVS | domain supply connections missing | `connect_global_net`/PG connection rules |
| Retention failure in simulation | save/restore not sequenced or domain off too early | check controller timing and assertions |

## Related pages

[[rtl/low-power-rtl]], [[physical/floorplanning]], [[physical/power-integrity-and-signoff]], [[synopsys/spyglass-guide]].
