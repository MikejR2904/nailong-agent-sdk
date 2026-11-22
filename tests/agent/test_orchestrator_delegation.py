import pytest
from pydantic import ValidationError

from nailong_agent_sdk.agent.orchestrator import OrchestrationPolicy
from nailong_agent_sdk.agent.orchestrator.models import GrantExpansion
from tests.support.orchestration import close_all, make_factory, make_policy, make_request, pipeline


def delegated(*, delegator, expansions=(), capabilities=("utility.brief",), paths=()):
    base = make_policy(capabilities=capabilities).model_dump(mode="json")
    base["profiles"][0]["capability_grant"]["allowed_paths"] = list(paths)
    base["delegator_grant"] = delegator
    base["grant_expansions"] = list(expansions)
    return OrchestrationPolicy.model_validate(base)


def owner(capabilities=("utility.brief",), paths=()):
    return {"role": "owner", "capabilities": list(capabilities), "allowed_paths": list(paths)}


def expansion(**fields):
    return {"profile_id": "p1", "authorized_by": "lead.engineer", **fields}


def test_a_policy_without_a_delegator_grant_is_taken_as_given():
    policy = make_policy(capabilities=("utility.brief", "filesystem.delete"))
    assert policy.delegator_grant is None and policy.grant_expansions == []


def test_expansions_without_a_delegator_grant_are_refused():
    base = make_policy().model_dump(mode="json")
    base["grant_expansions"] = [expansion(capabilities=["utility.brief"])]
    with pytest.raises(ValidationError, match="grant_expansions require a delegator_grant"):
        OrchestrationPolicy.model_validate(base)


def test_a_profile_inside_the_delegator_grant_is_accepted():
    policy = delegated(delegator=owner(("utility.brief", "filesystem.read")))
    assert policy.delegator_grant.role == "owner"


def test_a_profile_capability_the_delegator_lacks_is_refused_by_name():
    with pytest.raises(ValidationError) as excinfo:
        delegated(
            delegator=owner(("utility.brief",)), capabilities=("utility.brief", "filesystem.delete")
        )
    message = str(excinfo.value)
    assert "Profile \"p1\" grants capabilities ['filesystem.delete']" in message
    assert 'delegator grant for role "owner"' in message and "no grant expansion" in message


def test_an_authorized_expansion_allows_exactly_the_listed_capability():
    policy = delegated(
        delegator=owner(),
        capabilities=("utility.brief", "filesystem.delete"),
        expansions=[expansion(capabilities=["filesystem.delete"])],
    )
    assert policy.grant_expansions[0].authorized_by == "lead.engineer"


def test_an_expansion_does_not_cover_a_capability_it_does_not_list():
    with pytest.raises(ValidationError, match=r"grants capabilities \['network.fetch'\]"):
        delegated(
            delegator=owner(),
            capabilities=("utility.brief", "filesystem.delete", "network.fetch"),
            expansions=[expansion(capabilities=["filesystem.delete"])],
        )


def test_an_expansion_cannot_list_a_capability_the_profile_does_not_grant():
    with pytest.raises(ValidationError, match=r"lists capabilities the profile does not grant"):
        delegated(delegator=owner(), expansions=[expansion(capabilities=["filesystem.delete"])])


def test_an_expansion_cannot_repeat_what_the_delegator_already_holds():
    with pytest.raises(ValidationError, match=r"capabilities \['utility.brief'\] that the deleg"):
        delegated(delegator=owner(), expansions=[expansion(capabilities=["utility.brief"])])


def test_an_expansion_for_an_unknown_profile_is_refused():
    with pytest.raises(ValidationError, match=r"unknown profiles: \['ghost'\]"):
        delegated(delegator=owner(), expansions=[expansion(profile_id="ghost", capabilities=["x"])])


def test_two_expansions_for_one_profile_are_refused():
    with pytest.raises(ValidationError, match="Grant expansion profile IDs"):
        delegated(
            delegator=owner(),
            capabilities=("utility.brief", "a", "b"),
            expansions=[expansion(capabilities=["a"]), expansion(capabilities=["b"])],
        )


def test_an_expansion_must_grant_something_and_name_who_authorized_it():
    with pytest.raises(ValidationError, match="at least one capability or allowed path"):
        GrantExpansion(profile_id="p1", authorized_by="lead")
    with pytest.raises(ValidationError, match="authorized_by"):
        GrantExpansion(profile_id="p1", capabilities=["a"], authorized_by="")
    with pytest.raises(ValidationError, match="authorized_by"):
        GrantExpansion(profile_id="p1", capabilities=["a"], authorized_by="x" * 129)


def test_a_path_inside_a_delegator_path_is_accepted():
    delegated(delegator=owner(paths=["design"]), paths=["design/rtl", "design"])


def test_a_path_outside_every_delegator_path_is_refused_and_named():
    with pytest.raises(ValidationError) as excinfo:
        delegated(delegator=owner(paths=["design"]), paths=["design/rtl", "constraints"])
    assert "allows paths ['constraints'] outside the delegator grant" in str(excinfo.value)


def test_a_delegator_with_no_paths_allows_no_profile_path():
    with pytest.raises(ValidationError, match=r"allows paths \['design'\]"):
        delegated(delegator=owner(paths=[]), paths=["design"])


def test_a_delegator_root_path_covers_every_relative_path():
    delegated(delegator=owner(paths=["."]), paths=["design", "constraints/top"])


def test_a_path_that_escapes_the_root_is_never_inside_the_delegator():
    with pytest.raises(ValidationError, match="outside the delegator grant"):
        delegated(delegator=owner(paths=["design"]), paths=["design/../../elsewhere"])


def test_a_sibling_with_a_shared_prefix_is_not_inside_the_delegator_path():
    with pytest.raises(ValidationError, match=r"allows paths \['design-old'\]"):
        delegated(delegator=owner(paths=["design"]), paths=["design-old"])


def test_path_spellings_are_compared_after_normalizing_separators():
    delegated(delegator=owner(paths=["design/rtl"]), paths=["design\\rtl\\core", "design/./rtl"])


def test_an_expansion_can_authorize_one_extra_path():
    delegated(
        delegator=owner(paths=["design"]),
        paths=["design", "constraints"],
        expansions=[expansion(allowed_paths=["constraints"])],
    )


def test_an_expansion_cannot_list_a_path_the_delegator_already_covers():
    with pytest.raises(ValidationError, match=r"allowed paths \['design'\] that the delegator"):
        delegated(
            delegator=owner(paths=["design"]),
            paths=["design"],
            expansions=[expansion(allowed_paths=["design"])],
        )


def test_an_expansion_cannot_list_a_path_the_profile_does_not_allow():
    with pytest.raises(ValidationError, match="lists allowed paths the profile does not grant"):
        delegated(
            delegator=owner(paths=["design"]),
            paths=["design"],
            expansions=[expansion(allowed_paths=["constraints"])],
        )


def test_prepare_records_each_delegation_and_its_authorizer(tmp_path):
    policy = delegated(
        delegator=owner(),
        capabilities=("utility.brief", "filesystem.delete"),
        expansions=[expansion(capabilities=["filesystem.delete"])],
    )
    orchestrator, record, _executed, services = pipeline(
        tmp_path, policy, make_request(blast=5), make_factory()
    )
    try:
        assert len(record.assignments) == 3
        assert all(
            item.delegation_expansion.authorized_by == "lead.engineer"
            for item in record.assignments
        )
        events = [
            event
            for event in services.telemetry.list_events(record.orchestration_id, limit=100)
            if event.event_type == "orchestration.delegated"
        ]
        assert len(events) == 3
        payload = events[0].payload
        assert payload["delegator_role"] == "owner" and payload["profile_id"] == "p1"
        assert payload["expanded_capability_ids"] == ["filesystem.delete"]
        assert payload["authorized_by"] == "lead.engineer"
        assert payload["capability_ids"] == ["filesystem.delete", "utility.brief"]
    finally:
        close_all(orchestrator, services)


def test_a_delegation_without_an_expansion_records_no_authorizer(tmp_path):
    orchestrator, record, _executed, services = pipeline(
        tmp_path, delegated(delegator=owner()), make_request(blast=5), make_factory()
    )
    try:
        assert all(item.delegation_expansion is None for item in record.assignments)
        events = [
            event
            for event in services.telemetry.list_events(record.orchestration_id, limit=100)
            if event.event_type == "orchestration.delegated"
        ]
        assert [event.payload["authorized_by"] for event in events] == [None, None, None]
        assert events[0].payload["expanded_capability_ids"] == []
    finally:
        close_all(orchestrator, services)


def test_a_policy_without_a_delegator_emits_no_delegation_events(tmp_path):
    orchestrator, record, _executed, services = pipeline(
        tmp_path, make_policy(), make_request(blast=5), make_factory()
    )
    try:
        types = {e.event_type for e in services.telemetry.list_events(record.orchestration_id)}
        assert "orchestration.delegated" not in types
    finally:
        close_all(orchestrator, services)
