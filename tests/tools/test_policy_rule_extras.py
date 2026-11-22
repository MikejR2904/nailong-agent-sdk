import pytest

from nailong_agent_sdk.observability.telemetry_models import DecisionSource, TelemetryAuthority
from nailong_agent_sdk.tools.authorization_policy import (
    AuthorizationPolicy,
    CallFeatures,
    DeciderClass,
    EffectivePolicy,
    PolicyRule,
    shortfall,
)
from tests.support.tools import call, run
from tests.tools.test_tiered_binding import blocked, world

D, M, H = DeciderClass.D, DeciderClass.M, DeciderClass.H
LEAD = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="lead")
INTERN = DecisionSource(authority=TelemetryAuthority.HUMAN, identifier="intern")


def policy(*rules, policy_id="p", default=D):
    return AuthorizationPolicy(
        policy_id=policy_id, version="1", rules=list(rules), default_required=default
    )


def features(path="constraints/top.sdc", role="worker", **arguments):
    return CallFeatures(
        "write_draft", "draft.write", "mutating", (path,), arguments or {"path": path}, role=role
    )


def test_a_rule_can_add_checks_limit_approvers_and_bind_content():
    rule = PolicyRule(
        id="sdc",
        required=H,
        when={"path": "constraints/*"},
        checks=["period-unchanged"],
        approvers=["lead", "signoff"],
        bind_content=True,
    )
    found = EffectivePolicy.of(policy(rule)).required_for(features())
    assert (found.cls, found.checks, found.approvers, found.bind_content) == (
        H,
        ("period-unchanged",),
        ("lead", "signoff"),
        True,
    )


def test_policies_combine_checks_as_a_union_and_approvers_as_an_intersection():
    one = policy(
        PolicyRule(id="a", required=M, checks=["c1"], approvers=["lead", "x"]), policy_id="one"
    )
    two = policy(PolicyRule(id="b", required=H, checks=["c2"], approvers=["lead"]), policy_id="two")
    found = EffectivePolicy.of(one, two).required_for(features())
    assert found.cls is H and found.checks == ("c1", "c2") and found.approvers == ("lead",)


def test_a_possibly_matching_rule_contributes_its_checks():
    rule = PolicyRule(id="risky", required=M, when={"x:risk": "high"}, checks=["review"])
    found = EffectivePolicy.of(policy(rule)).required_for(features())
    assert found.checks == ("review",) and found.unresolved == ("x:risk",)


def test_checks_fail_closed_when_unregistered_raising_or_false():
    def boom(call):
        raise RuntimeError("no report")

    rule = PolicyRule(id="sdc", required=D, checks=["missing", "boom", "no", "yes"])
    effective = EffectivePolicy.of(
        policy(rule), checks={"boom": boom, "no": lambda call: False, "yes": lambda call: True}
    )
    failed = effective.failed_checks(effective.required_for(features()), features())
    assert failed == [
        'check "missing" is not registered, so it cannot pass',
        'check "boom" raised RuntimeError: no report',
        'check "no" rejected the call',
    ]


def test_only_a_listed_approver_satisfies_a_limited_rule():
    rule = PolicyRule(id="sdc", required=H, approvers=["lead"])
    required = EffectivePolicy.of(policy(rule)).required_for(features())
    assert shortfall(required, LEAD.authority, "lead") is None
    assert "lets only lead decide; intern is not one of them" in shortfall(
        required, INTERN.authority, "intern"
    )


def test_the_role_is_a_feature_rules_can_name():
    rule = PolicyRule(id="workers", required=H, when={"role": "worker"})
    effective = EffectivePolicy.of(policy(rule))
    assert effective.required_for(features(role="worker")).cls is H
    assert effective.required_for(features(role="lead")).cls is D


def test_empty_entries_and_repeats_are_refused():
    with pytest.raises(ValueError, match="empty entry in checks"):
        PolicyRule(id="r", required=D, checks=[" "])
    with pytest.raises(ValueError, match="approvers"):
        PolicyRule(id="r", required=D, approvers=["a", "a"])


def test_old_policies_keep_their_digest():
    plain = policy(PolicyRule(id="r", required=H))
    from nailong_agent_sdk.foundations.hashing import canonical_hash

    dumped = plain.model_dump(mode="json")
    for rule in dumped["rules"]:
        for name in ("checks", "approvers", "bind_content"):
            rule.pop(name)
    assert plain.digest == canonical_hash(dumped)


def harness(tmp_path, rule, checks=None):
    effective = EffectivePolicy.of(policy(rule, default=D), checks=checks)
    return world(tmp_path, authorization_policy=effective)


def grant(context, result, source=LEAD):
    context.approvals.submit(result.output["approval_id"], True, "ok", source=source)


def test_a_content_bound_approval_does_not_cover_other_content_at_the_path(tmp_path):
    rule = PolicyRule(id="out", required=H, when={"path": "out.txt"}, bind_content=True)
    executor, context, _sink = harness(tmp_path, rule)
    first = run(call(executor, "write_draft", path="out.txt", content="v1"))
    grant(context, first)
    assert run(call(executor, "write_draft", path="out.txt", content="v1")).status == "succeeded"
    assert blocked(run(call(executor, "write_draft", path="out.txt", content="v2")))


def test_the_harness_runs_the_rule_checks_after_the_decision(tmp_path):
    rule = PolicyRule(id="out", required=H, checks=["small"])
    small = {"small": lambda call: len(str(call.arguments.get("content", ""))) < 5}
    executor, context, sink = harness(tmp_path, rule, small)
    first = run(call(executor, "write_draft", path="out.txt", content="tiny"))
    grant(context, first)
    assert run(call(executor, "write_draft", path="out.txt", content="tiny")).status == "succeeded"
    large = run(call(executor, "write_draft", path="out.txt", content="much too long"))
    assert large.status == "blocked" and 'check "small" rejected the call' in large.error


def test_an_approver_outside_the_list_cannot_decide(tmp_path):
    rule = PolicyRule(id="out", required=H, approvers=["lead"])
    executor, context, _sink = harness(tmp_path, rule)
    first = run(call(executor, "write_draft", path="out.txt", content="v1"))
    with pytest.raises(ValueError, match="only by lead; intern is not one of them"):
        grant(context, first, INTERN)
    grant(context, first, LEAD)
    assert run(call(executor, "write_draft", path="out.txt", content="v1")).status == "succeeded"
