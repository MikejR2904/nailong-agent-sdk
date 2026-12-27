# Planted errors on four agent SDKs

The same small team tasks run on our own agent loop, LangGraph, the OpenAI Agents SDK and the Claude
Agent SDK. Each run has one wrong value planted at a known place, and `attribute_root_cause` is asked
where the wrong final answer came from. **Everything is scripted and no model is called.** What an agent
says is computed from the text its SDK really gave it, so a wrong value travels only over the links that
SDK has.

```
uv pip install --python <an environment> -e ".[langgraph,openai-agents,claude-agent]"
python benchmarks/cross_sdk/run.py --seeds 25 --out rows.json
python benchmarks/cross_sdk/run.py --seeds 25 --cut
```

Share of runs in which the first cause named is exactly the planted one, 25 runs in each cell, on
2026-12-27. The 25 teams are the same for every SDK.

| Planted error | Our own SDK | LangGraph 1.3.6 | OpenAI Agents 0.30.0 | Claude Agent SDK 0.2.205 |
|---|---:|---:|---:|---:|
| A tool returns a wrong value | 25/25 | 25/25 | 25/25 | 25/25 |
| An agent copies a value wrongly | 25/25 | 25/25 | 25/25 | 25/25 |
| A wrong value passes through a file | 25/25 | 25/25 | 25/25 | 25/25 |
| A wrong value passes out of sight | 0/25 | 0/25 | 0/25 | 0/25 |

"Out of sight" means one tool keeps the value in memory and another returns it later. No record links the
two, so the report names the call that brought the value back. That is the same on every SDK, ours included.

With one link left unconnected, as when an adapter is only half installed:

| SDK | What was left out | Exact cause | What the report names instead |
|---|---|---:|---|
| LangGraph | Nodes call plain functions and not LangChain tools | 0/25 | The right agent in 25/25, by its answer and not its call |
| OpenAI Agents | The agents used as tools are not given the hooks | 0/25 | The manager's call to that agent |
| Claude Agent SDK | No file rule | 0/25 | The call that read the file |

What this shows is that the records of the four SDKs carry the same links. It does not show how well
tracing works with real models:

* The scripted agents repeat values exactly. A real model rewords, and a link found by matching text is
  then missed. The check that says which value is wrong is perfect here and is not in real use.
* For the Claude Agent SDK the real client and its hook protocol run, and the command-line program at the
  other end is our script, written from the documented hook inputs.
* When an agent copies a value wrongly, no single model decision is linked to it on any SDK. The report
  names the agent and its answer.
* The first full run found LangGraph at 19/25 for wrong copies. The six misses were runs whose last agent
  made the mistake, and our own report named nothing in that case on any SDK. That was fixed in
  `attribute_root_cause`, and the table is from after the fix.

The rows are in `results/scripted_25_seeds.json`. "agent" counts the right agent, "listed" the right agent
anywhere in the report, and "decided" a first cause tied to a recorded model decision.
