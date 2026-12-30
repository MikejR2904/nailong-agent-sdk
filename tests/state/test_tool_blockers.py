from nailong_agent_sdk.foundations.contracts import ToolCall, ToolExecutionResult
from nailong_agent_sdk.memory.context_projection import InMemoryToolResultJournal
from nailong_agent_sdk.state.project_state_engine import ProjectStateReducer
from nailong_agent_sdk.state.project_state_store import InMemoryProjectStateStore
from tests.support.project_state import SCHEMA


class Project:
    def __init__(self):
        self.store = InMemoryProjectStateStore()
        self.store.ensure("p", SCHEMA)
        self.journal = InMemoryToolResultJournal()
        self.count = 0

    def call(self, status, name="edit", **arguments):
        self.count += 1
        call = ToolCall(id=f"c{self.count}", name=name, arguments=arguments)
        error = None if status == "succeeded" else "refused"
        result = ToolExecutionResult(status=status, error=error)
        handle = self.journal.record(call, result)
        return self.store.apply("p", ProjectStateReducer.tool_transition(call, result, handle))


def blockers(state):
    return [item.blocker_id for item in state.blocked]


def test_the_same_call_succeeding_later_removes_its_blocker():
    project = Project()
    assert blockers(project.call("blocked", path="a.v")) == ["tool:c1"]
    assert blockers(project.call("succeeded", path="a.v")) == []


def test_another_call_of_the_same_tool_leaves_the_blocker():
    project = Project()
    project.call("blocked", path="a.v")
    assert blockers(project.call("succeeded", path="b.v")) == ["tool:c1"]
    assert blockers(project.call("succeeded", name="read", path="a.v")) == ["tool:c1"]


def test_a_call_refused_again_is_one_blocker():
    project = Project()
    project.call("blocked", path="a.v")
    assert blockers(project.call("blocked", path="a.v")) == ["tool:c2"]


def test_hundreds_of_refused_calls_do_not_stop_the_project_state():
    project = Project()
    for number in range(400):
        state = project.call("blocked", path=f"{number}.v")
    assert blockers(state)[-1] == "tool:c400" and len(state.blocked) < 400
    assert project.call("succeeded", path="done.v").last_action.status == "succeeded"


def test_a_key_in_a_tool_result_is_masked_in_the_project_state():
    project = Project()
    call = ToolCall(id="k", name="read", arguments={})
    result = ToolExecutionResult(
        status="succeeded", output={"text": "token ghp_" + "a1B2" * 9 + " end"}
    )
    handle = project.journal.record(call, result)
    state = project.store.apply("p", ProjectStateReducer.tool_transition(call, result, handle))
    assert "a1B2a1B2" not in state.model_dump_json()
