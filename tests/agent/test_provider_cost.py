import pytest

from nailong_agent_sdk.agent.model import ProviderUsage
from nailong_agent_sdk.agent.openai_compatible.chat import _provider_usage
from nailong_agent_sdk.foundations.errors import AgentSdkError
from tests.agent.test_base_agent_edges import UsageModel, run_with_telemetry
from tests.support.chat_provider import chat


def reply(usage):
    return chat(content="{}", usage=usage)


def test_a_cost_the_provider_reports_is_read_from_its_usage():
    usage = _provider_usage(reply({"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.0000903}))
    assert usage is not None and usage.reported_cost == pytest.approx(0.0000903)


def test_usage_without_a_cost_leaves_it_unreported():
    usage = _provider_usage(reply({"prompt_tokens": 10, "completion_tokens": 5}))
    assert usage is not None and usage.reported_cost is None


@pytest.mark.parametrize("bad", [-0.1, "0.2", True, [1]])
def test_a_cost_that_is_not_a_non_negative_number_is_refused_with_its_value(bad):
    with pytest.raises(AgentSdkError, match="usage cost must be a non-negative number"):
        _provider_usage(reply({"prompt_tokens": 1, "cost": bad}))


def test_a_negative_cost_cannot_be_held_as_usage():
    with pytest.raises(ValueError, match="reported_cost must be non-negative"):
        ProviderUsage(reported_cost=-1.0)


def test_a_reported_cost_becomes_a_metric_and_an_unreported_one_is_unavailable(tmp_path):
    paid = run_with_telemetry(
        tmp_path / "paid", UsageModel(ProviderUsage(input_tokens=5, reported_cost=0.0021))
    )
    (observation,) = paid["model.provider_reported_cost"]
    assert observation.value == pytest.approx(0.0021)
    assert observation.availability.value == "available"
    free = run_with_telemetry(tmp_path / "free", UsageModel(ProviderUsage(input_tokens=5)))
    (missing,) = free["model.provider_reported_cost"]
    assert missing.value is None and missing.availability.value == "unavailable"
    assert (
        missing.unavailable_reason == "Selected provider did not report a cost for this response."
    )
