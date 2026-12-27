from nailong_agent_sdk.integrations.adaptation import (
    ProposedCall,
    ToolCapability,
    capability_gate,
    every,
    only_tools,
)
from nailong_agent_sdk.tools.policy import CapabilityGrant, CapabilityPolicy, SideEffectClass


def call(tool, agent="cy", **arguments):
    return ProposedCall("run", agent, tool, "c", arguments)


def test_our_capability_policy_decides_for_another_sdks_tools(tmp_path):
    grants = [
        CapabilityGrant(role="cy", capabilities=["filesystem.read", "x"], allowed_paths=["in"])
    ]
    tools = {
        "open": ToolCapability("filesystem.read", SideEffectClass.READ_ONLY, ("path",)),
        "send": ToolCapability("x", SideEffectClass.PROCESS),
    }
    gate = capability_gate(CapabilityPolicy(grants), tools, tmp_path)
    assert gate(call("open", path="in/a.txt")) is None
    assert gate(call("open", path="../a.txt")) is not None
    assert "sensitive-path" in gate(call("open", path="in/.env"))
    assert "lacks capability" in gate(call("open", agent="dee", path="in/a.txt"))
    assert "requires a typed approval" in gate(call("send"))
    assert 'Tool "bash" has no declared capability' in gate(call("bash"))
    assert "holds no path" in gate(call("open"))


def test_the_first_rule_that_refuses_gives_the_reason():
    gate = every(only_tools({"*": ["a", "b"]}), only_tools({"cy": ["a"]}))
    assert gate(call("a")) is None
    assert gate(call("b")) == 'Agent "cy" may not use tool "b".'
