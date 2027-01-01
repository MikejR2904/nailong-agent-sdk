# Examples

Each script runs on its own, without a key and without cost: a scripted model stands in for a real one.
Run them from the repository root, for example `uv run python examples/quick_start.py`. To use a real
model, replace `ScriptedModel` with `openai_chat(...)` or `anthropic_messages(...)` from `nailong_agent_sdk.starter`.

| Script | What it shows |
|---|---|
| [`quick_start.py`](quick_start.py) | One agent with one tool |
| [`governed_core_tools.py`](governed_core_tools.py) | Reading, writing and commands under permissions |
| [`self_evolving_tools.py`](self_evolving_tools.py) | An agent proposes a tool, a reviewer approves it |
| [`grounded_retrieval.py`](grounded_retrieval.py) | Answers that name the line they rest on |
| [`multi_agent_starter.py`](multi_agent_starter.py) | A supervisor with specialists, and a fan-out |
| [`multi_agent_pipeline.py`](multi_agent_pipeline.py) | Two researchers in parallel and a writer who waits for both |
| [`multi_agent_planner.py`](multi_agent_planner.py) | A model splits a request into tasks |
| [`orchestration.py`](orchestration.py) | A plan that runs only after approval |
| [`elastic_exploration.py`](elastic_exploration.py) | An agent asks for exploration beyond its plan |
| [`durable_runtime_with_pask.py`](durable_runtime_with_pask.py) | A run that keeps its state and records on disk |
| [`custom_verification_and_profiling.py`](custom_verification_and_profiling.py) | Your own check on an answer, and a profile of the run |
| [`developer_tools_workflow.py`](developer_tools_workflow.py) | Checking a run's records from the command line |
| [`framework_interoperability.py`](framework_interoperability.py) | LangChain and LangGraph around the SDK (needs the `interop` extra) |
