import json

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.observability.telemetry_models import TelemetryAuthority
from nailong_agent_sdk.tools.authorization_policy import (
    AuthorizationPolicy,
    CallFeatures,
    DeciderClass,
    EffectivePolicy,
    PolicyRule,
    class_of,
    shortfall,
)

D, M, H = DeciderClass.D, DeciderClass.M, DeciderClass.H


def call(tool="write_draft", capability="draft.write", side_effect="mutating", paths=(), **args):
    return CallFeatures(tool, capability, side_effect, tuple(paths), args)


def rule(identifier, required, **when):
    return PolicyRule(id=identifier, required=required, when=when)


def policy(*rules, default=H, policy_id="p", version="1"):
    return AuthorizationPolicy(
        policy_id=policy_id, version=version, rules=list(rules), default_required=default
    )


def need(*policies, derive=None, advice=None, **features):
    effective = EffectivePolicy.of(*policies, derive=derive)
    return effective.required_for(call(**features), advice=advice)


def test_the_classes_rank_a_check_below_a_model_below_a_person():
    assert D.rank < M.rank < H.rank


@pytest.mark.parametrize(
    ("authority", "expected"),
    [
        (TelemetryAuthority.HUMAN, H),
        (TelemetryAuthority.MODEL_MEDIATED, M),
        (TelemetryAuthority.DETERMINISTIC, D),
        (TelemetryAuthority.SYSTEM, D),
        (TelemetryAuthority.TOOL, D),
        ("human", H),
        (None, D),
    ],
)
def test_an_authority_counts_as_the_class_of_whoever_it_names(authority, expected):
    assert class_of(authority) is expected


def test_the_first_matching_rule_wins():
    both = policy(rule("R1", H, tool="write_draft"), rule("R2", D, tool="write_draft"))
    found = need(both)
    assert (found.cls, found.rule_id, found.policy_id) == (H, "R1", "p")


def test_a_call_no_rule_matches_needs_the_default_class_under_the_default_rule():
    found = need(policy(rule("R1", D, tool="other")))
    assert (found.cls, found.rule_id) == (H, "default")


def test_a_policy_can_make_its_default_permissive_and_name_it():
    permissive = AuthorizationPolicy(
        policy_id="p", version="1", default_required=D, default_rule_id="fallback"
    )
    found = need(permissive)
    assert (found.cls, found.rule_id) == (D, "fallback")


def test_a_rule_with_several_conditions_needs_all_of_them():
    both = policy(rule("R1", D, tool="write_draft", side_effect="mutating"))
    assert need(both).cls is D
    assert need(both, side_effect="destructive").cls is H


def test_a_condition_may_list_alternatives():
    listed = policy(rule("R1", D, capability=["draft.write", "notes.write"]))
    assert need(listed, capability="notes.write").cls is D
    assert need(listed, capability="files.erase").cls is H


def test_a_path_condition_matches_a_glob_against_any_requested_path():
    scoped = policy(rule("R1", D, path="work/*"))
    assert need(scoped, paths=["work/a.txt"]).cls is D
    assert need(scoped, paths=["trash/a.txt", "work/b.txt"]).cls is D
    assert need(scoped, paths=["trash/a.txt"]).cls is H
    assert need(scoped).cls is H


def test_a_path_with_backslashes_is_matched_as_a_slash_path():
    scoped = policy(rule("R1", D, path="work/*"))
    assert need(scoped, paths=["work\\a.txt"]).cls is D


def test_an_argument_condition_compares_the_argument_as_text():
    by_mode = policy(rule("R1", D, **{"arg:mode": "dry-run"}))
    assert need(by_mode, mode="dry-run").cls is D
    assert need(by_mode, mode="apply").cls is H
    assert need(by_mode).cls is H


def test_a_large_argument_is_not_a_feature():
    by_text = policy(rule("R1", D, **{"arg:content": "x" * 300}))
    assert need(by_text, content="x" * 300).cls is H


def test_a_derived_feature_can_decide_and_a_missing_one_falls_to_the_default():
    by_audience = policy(
        rule("R3", H, **{"x:audience": "external"}),
        rule("R5", D, **{"x:audience": "internal"}),
        default=H,
    )

    def derive(features):
        recipient = features.arguments.get("recipient")
        if not isinstance(recipient, str) or "@" not in recipient:
            return {"audience": None}
        return {"audience": "internal" if recipient.endswith("@corp.example") else "external"}

    assert need(by_audience, derive=derive, recipient="a@corp.example").rule_id == "R5"
    assert need(by_audience, derive=derive, recipient="a@elsewhere.org").rule_id == "R3"
    unknown = need(by_audience, derive=derive)
    assert (unknown.cls, unknown.rule_id) == (H, "default")


def test_an_unknown_feature_cannot_skip_a_stricter_rule_for_a_laxer_one():
    guarded = policy(rule("R1", H, **{"x:risk": "high"}), rule("R2", D, tool="write_draft"))
    found = need(guarded, derive=lambda features: {"risk": None})
    assert (found.cls, found.rule_id, found.unresolved) == (H, "R1", ("x:risk",))
    settled = need(guarded, derive=lambda features: {"risk": "low"})
    assert (settled.cls, settled.rule_id, settled.unresolved) == (D, "R2", ())


def test_a_derived_feature_no_deriver_supplies_is_unknown():
    guarded = policy(rule("R1", M, **{"x:risk": "high"}), rule("R2", D, tool="write_draft"))
    assert (need(guarded).cls, need(guarded).rule_id) == (M, "R1")


def test_a_large_argument_is_unknown_and_raises_to_its_rule():
    guarded = policy(rule("R1", M, **{"arg:content": "secret"}), default=D)
    found = need(guarded, content="x" * 300)
    assert (found.cls, found.rule_id, found.unresolved) == (M, "R1", ("arg:content",))
    assert need(guarded).cls is D


def test_a_tool_that_declares_no_target_cannot_slip_past_a_path_rule():
    protected = policy(rule("R1", H, path="constraints/*"), default=D)
    effective = EffectivePolicy.of(protected)
    unknown = CallFeatures("save", "files.write", "mutating", (), {}, paths_known=False)
    found = effective.required_for(unknown)
    assert (found.cls, found.rule_id, found.unresolved) == (H, "R1", ("path",))
    elsewhere = CallFeatures("save", "files.write", "mutating", ("work/a.txt",), {})
    assert effective.required_for(elsewhere).cls is D


def test_a_rule_that_cannot_match_on_a_known_feature_does_not_raise():
    guarded = policy(rule("R1", H, tool="other", **{"x:risk": "high"}), default=D)
    assert need(guarded, derive=lambda features: {"risk": None}).cls is D


def test_two_policies_combine_as_a_floor_so_a_run_cannot_lower_the_configuration():
    config = policy(rule("C1", H, tool="write_draft"), policy_id="config")
    per_run = policy(rule("U1", D, tool="write_draft"), policy_id="run")
    found = need(config, per_run)
    assert (found.cls, found.rule_id, found.policy_id) == (H, "C1", "config")


def test_a_run_can_raise_what_the_configuration_asks():
    config = policy(rule("C1", D, tool="write_draft"), default=D, policy_id="config")
    per_run = policy(rule("U1", H, path="constraints/*"), default=D, policy_id="run")
    assert need(config, per_run, paths=["work/a"]).cls is D
    raised = need(config, per_run, paths=["constraints/top.sdc"])
    assert (raised.cls, raised.rule_id, raised.policy_id) == (H, "U1", "run")


def test_when_two_policies_ask_the_same_class_the_first_one_is_named():
    one = policy(rule("A1", M, tool="write_draft"), policy_id="first")
    two = policy(rule("B1", M, tool="write_draft"), policy_id="second")
    assert need(one, two).policy_id == "first"


def test_advice_can_raise_the_class_and_is_marked_as_advice():
    low = policy(rule("R1", D, tool="write_draft"))
    found = need(low, advice=H)
    assert found.cls is H and found.advised and found.rule_id == "R1"


def test_advice_cannot_lower_the_class():
    high = policy(rule("R1", H, tool="write_draft"))
    found = need(high, advice=D)
    assert found.cls is H and not found.advised


def test_no_policy_at_all_is_none_not_a_requirement():
    assert EffectivePolicy.of(None, None) is None
    with pytest.raises(ValueError, match="at least one authorization policy"):
        EffectivePolicy([])


def test_a_condition_on_something_that_is_not_a_feature_is_refused_with_the_valid_ones():
    with pytest.raises(ValidationError, match=r'conditions on "colour".*\[\'capability\''):
        rule("R1", D, colour="red")


def test_an_empty_condition_value_is_refused():
    with pytest.raises(ValidationError, match='empty value for "tool"'):
        rule("R1", D, tool="")


def test_rule_ids_must_be_distinct_and_the_default_id_must_not_collide():
    with pytest.raises(ValidationError, match="Authorization rule ids must be unique"):
        policy(rule("R1", D, tool="a"), rule("R1", H, tool="b"))
    with pytest.raises(ValidationError, match='default rule id "R1" is also a rule id'):
        AuthorizationPolicy(
            policy_id="p", version="1", rules=[rule("R1", D, tool="a")], default_rule_id="R1"
        )


def test_the_digest_follows_the_content():
    one = policy(rule("R1", D, tool="a"))
    assert one.digest == policy(rule("R1", D, tool="a")).digest
    assert one.digest != policy(rule("R1", H, tool="a")).digest


def test_a_policy_loads_from_a_json_file(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text(
        json.dumps(
            {
                "policy_id": "ops",
                "version": "2026-11-22",
                "default_required": "H",
                "rules": [
                    {
                        "id": "R2",
                        "required": "D",
                        "description": "a write inside work/",
                        "when": {"tool": "write_draft", "path": "work/*"},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    loaded = AuthorizationPolicy.load(path)
    assert loaded.policy_id == "ops" and loaded.rules[0].required is D


def test_a_policy_file_that_is_invalid_names_the_file(tmp_path):
    path = tmp_path / "policy.json"
    path.write_text('{"policy_id": "ops"}', encoding="utf-8")
    with pytest.raises(ValueError, match=r'Authorization policy ".*policy.json" is invalid'):
        AuthorizationPolicy.load(path)


def test_a_decision_below_the_requirement_is_described_naming_rule_policy_and_classes():
    required = need(policy(rule("R3", H, tool="write_draft")))
    reason = shortfall(required, TelemetryAuthority.MODEL_MEDIATED, "judge-1")
    assert reason == 'Rule "R3" of policy "p" needs a H decision; judge-1 decided as M.'


def test_a_decision_that_meets_or_exceeds_the_requirement_has_no_shortfall():
    required = need(policy(rule("R1", M, tool="write_draft")))
    assert shortfall(required, TelemetryAuthority.MODEL_MEDIATED, "judge") is None
    assert shortfall(required, TelemetryAuthority.HUMAN, "alice") is None


def test_a_decision_with_no_recorded_authority_counts_as_the_lowest_class():
    required = need(policy(rule("R1", M, tool="write_draft")))
    assert shortfall(required, None, None) == (
        'Rule "R1" of policy "p" needs a M decision; the decider decided as D.'
    )
