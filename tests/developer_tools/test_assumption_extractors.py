from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import ReasoningCueExtractor, StructuralExtractor, run_panel
from nailong_agent_sdk.tools.requirement_support import Atom
from tests.agent import test_task_decisions as decisions
from tests.developer_tools.test_reasoning_attached import copy, reasoned
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat

REQUEST = "Total the sales for the East and West regions."


def test_a_field_nothing_mentions_is_a_choice_about_the_shape():
    artifacts = {
        "out.json": [
            Atom(atom_id="/East", text="120"),
            Atom(atom_id="/currency", text="USD"),
            Atom(atom_id="/0", text="x"),
        ]
    }
    (found,) = StructuralExtractor().extract(REQUEST, artifacts, [])
    assert found.slot == "currency" and found.kind == "structure"
    assert found.atom == "out.json#/currency" and "neither the request" in found.statement


def test_a_name_or_value_the_agent_was_given_is_not_a_finding():
    artifacts = {
        "out.json": [
            Atom(atom_id="/currency", text="USD"),
            Atom(atom_id="/note", text="rounded"),
        ]
    }
    assert StructuralExtractor().extract(REQUEST, artifacts, ["Report the currency."]) != []
    only_currency = {"out.json": [Atom(atom_id="/currency", text="USD")]}
    assert StructuralExtractor().extract(REQUEST, only_currency, ["Report the currency."]) == []
    by_value = {"out.json": [Atom(atom_id="/unit", text="regions")]}
    assert StructuralExtractor().extract(REQUEST, by_value, []) == []


def test_a_column_is_one_choice_however_many_rows_carry_it():
    cells = [Atom(atom_id=f"{row}:rounding", text="half-up") for row in (1, 2, 3)]
    (found,) = StructuralExtractor().extract(REQUEST, {"out.csv": cells}, [])
    assert found.slot == "rounding" and "(and 2 more)" in found.statement


def test_reasoning_sentences_that_say_assuming_or_defaulting_are_found_once():
    text = (
        "The request names two regions. I'll assume ties go to East. "
        "By default I will round to whole units. Then I write the file. "
        "I'll assume ties go to East."
    )
    found = ReasoningCueExtractor([(2, text)]).extract(REQUEST, {}, [])
    statements = [item.statement for item in found]
    assert len(found) == 2 and all("turn 2" in s for s in statements)
    assert any("ties go to East" in s for s in statements)
    assert any("By default" in s for s in statements)
    assert all(item.kind == "reasoning" and item.atom is None for item in found)
    assert ReasoningCueExtractor([(1, "The totals are added.")]).extract(REQUEST, {}, []) == []


def test_the_reasoning_extractor_reads_the_run_it_is_given(tmp_path):
    declare, write = copy(decisions.DECLARE), copy(decisions.WRITE)
    reasoned(declare, "Nothing says which file name to use. I'll pick out.txt for simplicity.")
    reasoned(write, "Writing now.")
    services = AgentRuntimeServices.open(tmp_path / "service")
    runner = AgentTaskRunner(
        services, transport=ScriptedChatTransport([declare, write, final_chat()])
    )
    arun(runner.run(decisions.AGENT, task(), decisions.options(record_model_turns=True)))
    extractor = ReasoningCueExtractor.from_run(services.run_root, "t1")
    found = extractor.extract(REQUEST, {}, [])
    assert any("out.txt" in item.statement for item in found)
    assert extractor.family == "agent-reasoning"
    groups = run_panel([extractor], REQUEST, {}, [])
    assert groups and groups[0].families == ["agent-reasoning"]
