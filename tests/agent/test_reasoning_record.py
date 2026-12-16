import json

import pytest

from nailong_agent_sdk.agent.anthropic_messages.messages import (
    _reported_reasoning as anthropic_reasoning,
)
from nailong_agent_sdk.agent.model import ModelReasoning, ModelTurnResponse, ProviderUsage
from nailong_agent_sdk.agent.model_recording import (
    MODEL_TURN_DIRECTORY,
)
from nailong_agent_sdk.agent.model_replay import (
    ServedModel,
    load_recorded_run,
    recorded_envelopes,
)
from nailong_agent_sdk.agent.openai_compatible.chat import (
    _reported_reasoning as openai_reasoning,
)
from nailong_agent_sdk.agent.runtime import AgentRuntimeServices
from nailong_agent_sdk.agent.task_runner import AgentTaskRunner
from nailong_agent_sdk.developer_tools import (
    ReasoningState,
    TextOriginVerdict,
    TextVenue,
    locate_text,
    show_reasoning,
)
from nailong_agent_sdk.developer_tools.model_record import (
    ModelRecordProblemKind as Kind,
)
from nailong_agent_sdk.developer_tools.model_record import verify_model_record
from nailong_agent_sdk.foundations.contracts import AgentRunStatus
from tests.agent.test_model_recording import AGENT, WRITE, options
from tests.support.agents import arun, task
from tests.support.chat_provider import ScriptedChatTransport, final_chat


def with_reasoning(body, **message):
    body["choices"][0]["message"].update(message)
    return body


THOUGHT = "The east total in the table is 2043, so the file should say 2043."
LATER = "The file is written; the answer can be given."
FINAL_TEXT = final_chat()["choices"][0]["message"]["content"]


def reasoned_bodies():
    return [
        with_reasoning(json.loads(json.dumps(WRITE)), reasoning_content=THOUGHT),
        with_reasoning(
            final_chat(),
            content=f"<think>{LATER}</think>" + final_chat()["choices"][0]["message"]["content"],
        ),
    ]


def run(tmp_path, bodies=None, name="service", **fields):
    services = AgentRuntimeServices.open(tmp_path / name)
    runner = AgentTaskRunner(services, transport=ScriptedChatTransport(bodies or reasoned_bodies()))
    result = arun(runner.run(AGENT, task(), options(**fields)))
    assert result.status is AgentRunStatus.COMPLETED, result.reason
    return services


def test_the_reasoning_a_provider_reports_is_stored_and_named_in_the_envelope(tmp_path):
    services = run(tmp_path)
    first, second = recorded_envelopes(services.run_root, "t1")
    assert first.reasoning_kind == "reported" and first.reasoning_chars == len(THOUGHT)
    assert second.reasoning_kind == "reported" and second.reasoning_chars == len(LATER)
    assert first.recomputed_sha256() == first.envelope_sha256
    report = show_reasoning(services.run_root, "t1")
    assert [item.state for item in report.turns] == [ReasoningState.REPORTED] * 2
    assert report.turns[0].text == THOUGHT and report.turns[1].text == LATER
    assert report.turns[0].provider_field == "reasoning_content"
    assert report.turns[1].provider_field == "content"
    assert report.recorded_turns == 2


def test_one_turn_can_be_read_and_the_text_left_out(tmp_path):
    services = run(tmp_path)
    one = show_reasoning(services.run_root, "t1", turn=2, include_text=False)
    assert [item.turn for item in one.turns] == [2] and one.turns[0].text is None
    assert one.turns[0].chars == len(LATER)


def test_a_turn_the_provider_gave_no_reasoning_for_says_so_and_hashes_as_before(tmp_path):
    services = run(tmp_path, bodies=[WRITE, final_chat()])
    envelopes = recorded_envelopes(services.run_root, "t1")
    assert all(item.reasoning_sha256 is None for item in envelopes)
    assert all(item.recomputed_sha256() == item.envelope_sha256 for item in envelopes)
    report = show_reasoning(services.run_root, "t1")
    assert {item.state for item in report.turns} == {ReasoningState.NOT_RECORDED}
    assert report.recorded_turns == 0


def test_recording_can_leave_the_reasoning_out(tmp_path):
    services = run(tmp_path, record_reasoning=False)
    assert all(
        item.reasoning_sha256 is None for item in recorded_envelopes(services.run_root, "t1")
    )


def test_a_provider_that_counts_reasoning_but_returns_none_is_recorded_as_opaque(tmp_path):
    counted = {"completion_tokens_details": {"reasoning_tokens": 42}}
    bodies = [json.loads(json.dumps(WRITE)), final_chat()]
    bodies[0]["usage"] = counted
    services = run(tmp_path, bodies=bodies)
    first = show_reasoning(services.run_root, "t1").turns[0]
    assert first.state is ReasoningState.OPAQUE and first.tokens == 42 and first.chars == 0
    assert verify_model_record(services.run_root, "t1").reasoning_opaque_turns == 1


def test_redaction_is_applied_to_the_reasoning_before_it_is_stored(tmp_path):
    services = run(tmp_path, redaction={"patterns": ["2043"]})
    text = show_reasoning(services.run_root, "t1").turns[0].text
    assert "2043" not in text and "[redacted]" in text
    assert verify_model_record(services.run_root, "t1").ok


def test_an_intact_record_with_reasoning_verifies_and_counts_it(tmp_path):
    services = run(tmp_path)
    report = verify_model_record(services.run_root, "t1")
    assert report.ok and report.reasoning_turns == 2
    assert "2 turn(s) carry reasoning" in report.summary
    assert any("computation behind the answer" in item for item in report.not_examined)


def test_a_reasoning_body_that_was_changed_or_removed_is_found(tmp_path):
    services = run(tmp_path)
    first, second = recorded_envelopes(services.run_root, "t1")
    store = services.run_root / MODEL_TURN_DIRECTORY
    (store / f"{first.reasoning_sha256}.json").write_text(
        json.dumps({"kind": "reported", "text": "edited"}), encoding="utf-8"
    )
    (store / f"{second.reasoning_sha256}.json").unlink()
    kinds = {item.kind for item in verify_model_record(services.run_root, "t1").problems}
    assert {Kind.BODY_ALTERED, Kind.BODY_MISSING} <= kinds
    states = [item.state for item in show_reasoning(services.run_root, "t1").turns]
    assert states == [ReasoningState.BODY_ALTERED, ReasoningState.BODY_MISSING]


def test_an_envelope_edited_to_claim_other_reasoning_stops_hashing(tmp_path):
    services = run(tmp_path)
    envelope = recorded_envelopes(services.run_root, "t1")[0]
    forged = envelope.model_copy(update={"reasoning_chars": 3})
    assert forged.recomputed_sha256() != forged.envelope_sha256


def test_replay_serves_the_reasoning_with_the_turn(tmp_path):
    services = run(tmp_path)
    turns = load_recorded_run(services.run_root, "t1")
    assert turns[0].reasoning is not None and turns[0].reasoning["text"] == THOUGHT
    from nailong_agent_sdk.agent.model_recording import context_from_body

    served = arun(ServedModel(turns).next_turn(context_from_body(turns[0].request)))
    assert isinstance(served, ModelTurnResponse)
    assert served.reasoning == ModelReasoning(
        text=THOUGHT, provider_field="reasoning_content", tokens=None
    )


def test_a_value_the_model_wrote_that_nothing_showed_it_is_introduced_by_the_model(tmp_path):
    services = run(tmp_path)
    origin = locate_text(services.run_root, "t1", "2043")
    assert origin.verdict is TextOriginVerdict.INTRODUCED_BY_MODEL
    assert origin.first.turn == 1 and origin.first.venue is TextVenue.REASONED
    assert origin.complete and "nothing it had been shown" in origin.summary


def test_a_text_in_the_task_is_shown_first(tmp_path):
    services = run(tmp_path)
    request = load_recorded_run(services.run_root, "t1")[0].request
    needle = json.dumps(request["task"])[2:14]
    origin = locate_text(services.run_root, "t1", needle)
    assert origin.verdict is TextOriginVerdict.SHOWN_FIRST
    assert origin.first.turn == 1 and origin.first.venue is TextVenue.SHOWN
    assert origin.first.where in {"task", "prompt"}


def test_a_result_is_shown_only_after_the_call_that_produced_it(tmp_path):
    services = run(tmp_path)
    origin = locate_text(services.run_root, "t1", "drafted")
    venues = [(item.turn, item.venue) for item in origin.hits]
    assert (1, TextVenue.ANSWERED) in venues
    assert origin.verdict is TextOriginVerdict.INTRODUCED_BY_MODEL


def test_a_text_that_occurs_nowhere_is_not_found_and_an_empty_one_is_refused(tmp_path):
    services = run(tmp_path)
    origin = locate_text(services.run_root, "t1", "no such phrase anywhere")
    assert origin.verdict is TextOriginVerdict.NOT_FOUND and origin.first is None
    with pytest.raises(ValueError, match="non-empty"):
        locate_text(services.run_root, "t1", "")


def test_the_origin_is_marked_incomplete_when_an_earlier_turn_has_no_reasoning(tmp_path):
    bodies = [
        json.loads(json.dumps(WRITE)),
        with_reasoning(final_chat(), reasoning_content=THOUGHT),
    ]
    services = run(tmp_path, bodies=bodies)
    origin = locate_text(services.run_root, "t1", "2043")
    assert origin.first.turn == 2 and origin.turns_without_reasoning == [1]
    assert origin.complete is False and "may have reasoned it there" in origin.summary


def test_the_command_line_shows_reasoning_and_locates_text(tmp_path):
    from tests.support.developer_tool_runs import cli

    services = run(tmp_path)
    shown = cli("show-reasoning", services.run_root, "t1", "--turn", "1")
    assert shown.returncode == 0, shown.stderr
    assert json.loads(shown.stdout)["turns"][0]["text"] == THOUGHT
    found = cli("locate-text", services.run_root, "t1", "2043")
    assert json.loads(found.stdout)["verdict"] == "introduced-by-model"


class TestWhatAdaptersTakeAsReasoning:
    def usage(self, tokens):
        return ProviderUsage(reasoning_tokens=tokens)

    def test_a_reasoning_field(self):
        found = openai_reasoning({"content": "x", "reasoning": "step one"}, None)
        assert found == ModelReasoning(text="step one", provider_field="reasoning")

    def test_the_first_field_wins_when_a_provider_sends_the_same_text_twice(self):
        message = {"reasoning_content": "same", "reasoning": "same"}
        assert openai_reasoning(message, None).text == "same"

    def test_the_text_of_reasoning_details_when_there_is_no_field(self):
        message = {"reasoning_details": [{"text": "a"}, {"summary": "b"}, {"data": "ciphertext"}]}
        found = openai_reasoning(message, None)
        assert found.text == "a\n\nb" and found.provider_field == "reasoning_details"

    def test_tagged_blocks_in_the_answer(self):
        found = openai_reasoning({"content": "<think>plan</think>{}"}, self.usage(7))
        assert found.text == "plan" and found.provider_field == "content" and found.tokens == 7

    def test_counted_tokens_without_text_are_opaque(self):
        assert openai_reasoning({"content": "{}"}, self.usage(9)) == ModelReasoning(
            text="", kind="opaque", tokens=9
        )

    def test_nothing_reported_is_none(self):
        assert openai_reasoning({"content": "{}"}, self.usage(0)) is None
        assert openai_reasoning({"content": "{}"}, None) is None

    def test_anthropic_thinking_blocks_and_withheld_ones(self):
        content = [
            {"type": "thinking", "thinking": "first", "signature": "s"},
            {"type": "redacted_thinking", "data": "x"},
            {"type": "thinking", "thinking": "second"},
            {"type": "text", "text": "answer"},
        ]
        found = anthropic_reasoning(content)
        assert found.text == "first\n\nsecond" and found.withheld == 1

    def test_anthropic_withheld_only_is_opaque(self):
        found = anthropic_reasoning([{"type": "redacted_thinking", "data": "x"}])
        assert found.kind == "opaque" and found.withheld == 1 and found.text == ""
        assert anthropic_reasoning([{"type": "text", "text": "hi"}]) is None

    def test_an_opaque_reasoning_cannot_carry_text(self):
        with pytest.raises(ValueError, match="opaque"):
            ModelReasoning(text="x", kind="opaque")
        with pytest.raises(ValueError, match="non-negative"):
            ModelReasoning(text="", tokens=-1)


def test_a_streamed_turn_keeps_its_reasoning_whether_or_it_calls_a_tool():
    from nailong_agent_sdk.agent.openai_compatible.chat import _ChatStreamAccumulator

    def chunk(**fields):
        return {"id": "r1", "choices": [{"index": 0, "delta": fields, "finish_reason": None}]}

    final = _ChatStreamAccumulator()
    for item in (
        chunk(reasoning_content="weigh "),
        chunk(reasoning_content="it"),
        chunk(content="{}"),
    ):
        final.consume(item)
    message = final.finalize()["choices"][0]["message"]
    assert openai_reasoning(message, None).text == "weigh it"

    tagged = _ChatStreamAccumulator()
    for piece in ("<think>by tag</th", "ink>{}"):
        tagged.consume(chunk(content=piece))
    tagged.flush()
    message = tagged.finalize()["choices"][0]["message"]
    assert openai_reasoning(message, None).text == "by tag"
