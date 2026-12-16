# UVM guide: structure, phases, configuration, sequences and common errors

UVM (Universal Verification Methodology, IEEE 1800.2) is a SystemVerilog class library for
reusable, constrained-random, coverage-driven testbenches. Use it when you have protocol
interfaces and need reuse; a small block can use a simple testbench, see
[[verification/testbench-coding]].

## Component hierarchy

```
test
 +- env
     +- agent (per interface): sequencer, driver, monitor
     +- scoreboard / reference model (subscribes to monitor analysis ports)
     +- coverage collector (subscribes to monitors)
     +- virtual sequencer (coordinates sequences across agents)
```

- Driver: takes sequence items from the sequencer and drives pins through a virtual interface.
- Monitor: observes pins, builds transactions, publishes on an analysis port. Monitors never
  drive.
- Agent: active (has sequencer and driver) or passive (monitor only), set by config.
- Sequence: a stream of items; `uvm_sequence_item` holds fields and constraints.
- Scoreboard: compares observed output transactions with expected ones from a reference model fed
  by the input monitor.

## Phases

`build_phase` (top down, create components, get config) -> `connect_phase` (bottom up, connect TLM)
-> `end_of_elaboration` -> `start_of_simulation` -> `run_phase` (time-consuming, runs in parallel
with the runtime sub-phases) -> `extract` -> `check_phase` -> `report_phase` -> `final`.

- Only `run_phase` and its sub-phases consume time. Never put delays in the others.
- Control the end of simulation with objections: `phase.raise_objection(this)` at the start of a
  test's run_phase and `phase.drop_objection(this)` at the end; the simulation ends when all
  objections are dropped. Forgetting to raise gives a test that ends at time 0; forgetting to drop
  gives a hang (use a global timeout).

## Configuration and factory

- `uvm_config_db#(type)::set(context, "path", "field", value)` and `::get(this, "", "field",
  var)`. A `get` that fails returns 0: check it and print the field name:
  `if (!uvm_config_db#(virtual bus_if)::get(this, "", "vif", vif)) `uvm_fatal("NOVIF", "vif not
  set for " + get_full_name())`.
- The path and the type must match exactly between `set` and `get`. A virtual interface set as
  `virtual my_if` and retrieved as `virtual my_if.mon_mp` does not match.
- Factory: register every class (`` `uvm_component_utils`` / `` `uvm_object_utils``) and create
  with `type_id::create("name", this)`, never `new`. Then a test can override a type
  (`set_type_override_by_type`) to inject error behaviour without editing the environment.

## Sequences

- Write sequences with `` `uvm_do `` macros or `start_item/randomize/finish_item`; check
  `randomize()` success.
- Layer them: a virtual sequence starts per-agent sequences on virtual sequencer handles.
- Use `uvm_sequence_item` constraints for legality; use sequence-level constraints for scenario
  intent.
- Use `uvm_event`/`wait` sparingly; prefer TLM and sequence layering.
- Responses: when the driver returns a response, the sequence must call `get_response` or the
  sequencer queue fills.

## Reporting and exit

- `uvm_info/uvm_warning/uvm_error/uvm_fatal` with an ID and verbosity. Set the verbosity from the
  command line: `+UVM_VERBOSITY=UVM_MEDIUM`, `+UVM_TESTNAME=my_test`.
- The report summary at the end counts `UVM_ERROR` and `UVM_FATAL`: the regression script must fail
  the test on any nonzero count. Also fail on any warning not on an allow list.
- `UVM_MAX_QUIT_COUNT` stops after N errors if configured; make the run end predictably.

## Reuse tips

- Parameterize with configuration objects (`uvm_object` holding a config class) rather than many
  config_db strings.
- Keep protocol knowledge in the agent/VIP and scenario knowledge in sequences and tests.
- Register models (RAL): use the register abstraction layer for CSRs with a predictor and
  frontdoor/backdoor access; verify reset values and access types from the spec.
- Callbacks and analysis ports for hooks; do not reach into components by hierarchical names.

## Common UVM errors and causes

| Symptom | Cause | Fix |
|---|---|---|
| Test ends at time 0 with no activity | no objection raised | raise objection in run_phase |
| Hang at the end of the test | objection never dropped, or a thread waiting forever | drop objection; add a timeout; check `+UVM_OBJECTION_TRACE` |
| `UVM_FATAL ... NOVIF` / null virtual interface | config_db `set` path or type mismatch, or set after build | set before the component's build; match path and type |
| `UVM_ERROR ... Factory ... not registered` or `cannot find type` | missing `uvm_*_utils` macro or class not compiled | add registration; check compile order |
| Null object access in run | component created with `new` or not built | use factory create in build_phase; check `connect` |
| `randomize() failed` silently | contradictory constraints | check return; print constraint trace; simplify |
| Sequences hang on `finish_item` | driver does not call `item_done` | call `get_next_item` then `item_done` once per item |
| Scoreboard mismatch on every item | model or ordering differs from the spec | check which side is wrong from the spec, not the RTL |
| Different results per simulator | race at time zero or iteration order | use clocking blocks; initialize interfaces; avoid `fork` ordering assumptions |
| Package/ordering errors at compile | package compiled after use | list the package first; avoid cyclic imports |

## Debugging UVM runs

- Run with `+UVM_VERBOSITY=UVM_HIGH` for the failing component only (use
  `set_report_verbosity_level_hier`).
- Print the topology (`uvm_top.print_topology()`) to confirm components and connections.
- Use `+UVM_CONFIG_DB_TRACE` to see every config_db set and get [R].
- Use `+UVM_PHASE_TRACE` and `+UVM_OBJECTION_TRACE` to see phase flow [R].
- Check the TLM connections: an analysis port with no subscriber drops data without error.

## Related pages

[[verification/strategy]], [[verification/coverage-closure]], [[debug/simulation-debug]],
[[synopsys/vcs-guide]], [[cadence/xcelium-guide]].

Confidence tags `[V]` (confirmed in a public source) and `[R]` (recalled, confirm with the tool) are explained in [[start-here]].
