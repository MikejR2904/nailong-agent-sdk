# Valid/ready handshakes, skid buffers and AXI-style interfaces

Use when two blocks exchange data with `valid` and `ready`, when a stream drops or repeats a beat,
or when a block hangs waiting for another. Tags are explained in [[start-here]].

## The rules

1. A transfer happens on a clock edge where `valid && ready` are both high, and only then
   [S:gisselquist2021axi].
2. A transfer ALWAYS happens on that edge. Do not add a third condition (a state, an enable) to the
   test inside the receiver: if the state is wrong, lower `ready` instead. An extra condition loses
   the beat silently [S:gisselquist2021axi].
3. While `valid && !ready`, the sender holds `valid` and every payload bit (data, last, strobes, id)
   unchanged. The sender may change them only when `!valid || ready` [S:gisselquist2021axi].
4. `valid` is cleared by reset [S:gisselquist2021axi].
5. The sender must not wait for `ready` before it raises `valid`. The receiver may wait for `valid`
   before it raises `ready`. If both sides wait, the link deadlocks.
6. AXI allows no combinational path between the inputs and the outputs of an interface, so `ready`
   normally comes from a register [S:gisselquist2021axi]. In a private interface a combinational
   `ready` works, but it chains through every stage and becomes the critical path.

## Sender form that obeys rule 3

```
always_ff @(posedge clk or negedge rst_n)
  if (!rst_n)                 m_valid <= 1'b0;
  else if (!m_valid || m_ready) m_valid <= next_valid;

always_ff @(posedge clk)
  if (!m_valid || m_ready)    m_data <= next_data;   // last, strb and id go here too
```

A frequent bug is a side signal such as `last` that is registered without the `!m_valid || m_ready`
condition: it moves while the channel is stalled, and the packet ends on the wrong beat.

## Skid buffer: registered ready at full throughput

`in_ready` is a register output, so the sender sees a stall one cycle late. The second register
catches the beat that arrives in that cycle. Capacity is two beats, throughput one beat per cycle.

```
assign in_ready = !skid_valid;

always_ff @(posedge clk or negedge rst_n)
  if (!rst_n) begin
    out_valid <= 1'b0; skid_valid <= 1'b0;
  end else begin
    if (!out_valid || out_ready)
      out_valid <= skid_valid || in_valid;
    if (in_valid && in_ready && out_valid && !out_ready)
      skid_valid <= 1'b1;
    else if (out_ready)
      skid_valid <= 1'b0;
  end

always_ff @(posedge clk) begin
  if (!out_valid || out_ready) out_data  <= skid_valid ? skid_data : in_data;
  if (in_ready)                skid_data <= in_data;
end
```

This logic was checked for this wiki with a cycle model in Python: 3,000 random stall patterns, no
lost, repeated or reordered beat, and the output stable while stalled. The SystemVerilog text was
not run through a simulator or a synthesis tool.

## Pipelines with backpressure

- Simple form: every stage loads when `!stage_valid || next_ready`. The ready chain is
  combinational across all stages. Good for a few stages.
- Long pipelines: put a skid buffer every few stages to cut the chain.
- Alternative: let the pipeline run freely and give it a FIFO at the end with credits. Issue only
  when `free slots > beats in flight`. The FIFO needs at least as many entries as the pipeline has
  stages plus the credit return delay. This suits hard macros and memories that cannot stall.

## AXI points that cause most bugs

- Five independent channels. Write address and write data may arrive in either order or together:
  accept each on its own and join them internally.
- When reads and writes share one resource, do not raise both `awready` and `arready` and then serve
  one: the other request has been accepted and is lost [S:gisselquist2021axi].
- `bvalid` comes only after the last write data beat was accepted AND the address was accepted.
- A burst must not cross a 4 KB address boundary.
- Responses with the same ID return in order. Different IDs may be reordered.
- `wstrb` selects bytes. A memory that ignores it corrupts neighbours on narrow writes.

## Properties to bind on every interface

```
default clocking cb @(posedge clk); endclocking
default disable iff (!rst_n);

a_hold_valid: assert property (valid && !ready |=> valid);
a_hold_data:  assert property (valid && !ready |=> $stable(data));
a_no_x:       assert property (valid |-> !$isunknown(data));       // simulation only
c_stall:      cover  property (valid && !ready ##1 valid && ready);
c_back2back:  cover  property (valid && ready ##1 valid && ready);
```

Also check with a scoreboard: count of beats in equals count of beats out plus beats held, in order.
In formal, properties about the OTHER side are assumptions. Swap assert and assume when you verify
the other block, so each assumption is proven somewhere. See [[verification/formal-verification]].

## Test plan

Receiver always ready; receiver never ready for a long time; random ready at 10, 50 and 90 percent;
sender with gaps; stall on the first beat, on the last beat and on the beat before the last; reset
while stalled. A test in which `ready` is always high proves almost nothing about a handshake.

## Symptom table

| Symptom | Likely cause |
|---|---|
| One beat missing after a stall | receiver has an extra condition besides `valid && ready` |
| One beat repeated | sender does not advance on `valid && ready`, or advances a cycle late |
| Packet one beat short or long | `last` changes while stalled |
| Hang at start | each side waits for the other (rule 5) |
| Hang under load only | FIFO sized without beats in flight; credit lost; both address channels accepted |
| Timing fails on `ready` | combinational ready chain; add a skid buffer |

## Related pages

[[rtl/fsm-and-datapath]], [[rtl/clock-reset-cdc]], [[rtl/memories-and-sram]],
[[verification/assertions-sva]], [[verification/proving-checks-can-fail]],
[[debug/simulation-debug]].
