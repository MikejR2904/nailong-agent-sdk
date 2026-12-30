import pytest
from pydantic import ValidationError

from nailong_agent_sdk.tools.authorization_policy import (
    AuthorizationPolicy,
    CallFeatures,
    DeciderClass,
    EffectivePolicy,
)
from nailong_agent_sdk.tools.escalation import (
    EscalationPolicy,
    EscalationScorer,
    audited_call,
    novelty_key,
)
from nailong_agent_sdk.tools.policy import SideEffectClass

WEIGHTS = {"read_only": 0.0, "mutating": 1.0, "process": 2.0, "destructive": 4.0}


def policy(**fields):
    base = {
        "policy_id": "esc",
        "side_effect_weights": WEIGHTS,
        "unknown_path_weight": 2.0,
        "unresolved_argument_weight": 1.0,
        "wildcard_weight": 2.0,
        "novelty_weight": 1.0,
        "variance_weight": 3.0,
        "model_at": 2.0,
        "human_at": 4.0,
        "forced": ["destructive"],
        "audit_rate": 0.0,
        "seed": "s",
    }
    return EscalationPolicy(**{**base, **fields})


def call(side_effect="mutating", paths=("out/a.txt",), call_id="c1", **fields):
    base = {
        "tool": "write_draft",
        "capability": "draft.write",
        "side_effect": side_effect,
        "paths": tuple(paths),
        "arguments": {"path": "out/a.txt"},
        "call_id": call_id,
    }
    return CallFeatures(**{**base, **fields})


def test_a_read_only_call_needs_no_escalation():
    assert EscalationScorer(policy()).read(call("read_only")) is None
    assert EscalationScorer(policy()).read(call(SideEffectClass.READ_ONLY.value)) is None


def test_a_known_kind_of_mutation_stays_with_the_cheap_decider_and_a_new_one_is_raised():
    scorer = EscalationScorer(
        policy(novelty_weight=1.0, model_at=1.5), history=[novelty_key(call())]
    )
    familiar = scorer.read(call())
    assert familiar.cls is DeciderClass.D and familiar.reasons == ("score-low",)
    fresh = scorer.read(call(paths=("elsewhere/b.txt",)))
    assert fresh.cls is DeciderClass.M and fresh.score == 2.0
    scorer.record_approved(call(paths=("elsewhere/b.txt",)))
    assert scorer.read(call(paths=("elsewhere/b.txt",), call_id="c2")).cls is DeciderClass.D


def test_the_score_adds_what_is_unknown_wild_or_unstable():
    scorer = EscalationScorer(
        policy(), variance=lambda item: 0.5, history=[novelty_key(call(paths=("*.txt",)))]
    )
    wild = scorer.read(call(paths=("*.txt",)))
    assert wild.score == 1.0 + 2.0 + 1.5 and "wildcard-target" in wild.reasons
    assert wild.cls is DeciderClass.H
    unknown = scorer.read(call(paths=(), paths_known=False, arguments={"cmd": "x" * 300}))
    assert unknown.score == 1.0 + 2.0 + 1.0 + 1.5


def test_a_forced_condition_goes_to_a_person_whatever_the_score():
    scorer = EscalationScorer(
        policy(human_at=100.0, model_at=99.0, forced=["destructive", "process"])
    )
    destructive = scorer.read(call("destructive"))
    assert destructive.cls is DeciderClass.H and destructive.forced
    assert destructive.reasons[0] == "forced-destructive"
    assert scorer.read(call("process", call_id="c2")).cls is DeciderClass.H
    assert scorer.read(call("mutating", call_id="c3")).cls is DeciderClass.D
    narrower = EscalationScorer(
        policy(human_at=100.0, model_at=99.0, forced=["novel-destructive", "unknown-path"])
    )
    assert narrower.read(call("destructive")).forced
    narrower.record_approved(call("destructive"))
    assert not narrower.read(call("destructive", call_id="c2")).forced
    assert narrower.read(call(paths=(), paths_known=False, call_id="c3")).forced


def test_the_audit_sample_is_a_seeded_hash_so_it_can_be_checked_later():
    eager = policy(audit_rate=0.3, seed="alpha")
    hits = [item for item in range(400) if audited_call(eager, f"c{item}")]
    assert 90 < len(hits) < 150
    assert hits == [item for item in range(400) if audited_call(eager, f"c{item}")]
    assert hits != [
        item for item in range(400) if audited_call(policy(audit_rate=0.3, seed="beta"), f"c{item}")
    ]
    scorer = EscalationScorer(eager, history=[novelty_key(call())])
    chosen = f"c{hits[0]}"
    reading = scorer.read(call(call_id=chosen))
    assert reading.audited and reading.cls is DeciderClass.H and reading.reasons[0] == "audit"
    skipped = f"c{next(item for item in range(400) if item not in hits)}"
    assert not scorer.read(call(call_id=skipped)).audited
    assert not audited_call(policy(audit_rate=0.0), "c1") and audited_call(
        policy(audit_rate=1.0), "c1"
    )


def test_a_budget_holds_back_scored_escalations_for_a_batch_but_never_a_forced_one():
    scorer = EscalationScorer(
        policy(human_budget=2, model_at=0.5, human_at=1.0, forced=["destructive"])
    )
    first = scorer.read(call(call_id="a", paths=("x/1",)))
    second = scorer.read(call(call_id="b", paths=("y/2",)))
    third = scorer.read(call(call_id="c", paths=("z/3",)))
    assert [first.delivery, second.delivery, third.delivery] == ["now", "now", "batch"]
    assert scorer.read(call(call_id="c", paths=("z/3",))).delivery == "batch"
    assert scorer.read(call(call_id="a", paths=("x/1",))).delivery == "now"
    forced = scorer.read(call("destructive", call_id="d"))
    assert forced.delivery == "now" and scorer.prompts_shown == 3


def test_the_scorer_only_raises_the_class_the_policy_already_requires():
    base = AuthorizationPolicy(policy_id="p", version="1", default_required=DeciderClass.D)
    scorer = EscalationScorer(policy(forced=["destructive"]), history=[novelty_key(call())])
    effective = EffectivePolicy.of(base, advisor=scorer.advise)
    quiet = effective.required_for(call())
    assert quiet.cls is DeciderClass.D and not quiet.advised
    loud = effective.required_for(call("destructive", call_id="c9"))
    assert loud.cls is DeciderClass.H and loud.advised
    assert loud.rule_id == "default+escalated:forced-destructive"
    strict = AuthorizationPolicy(policy_id="p", version="1", default_required=DeciderClass.H)
    still = EffectivePolicy.of(strict, advisor=scorer.advise).required_for(call())
    assert still.cls is DeciderClass.H and not still.advised and still.rule_id == "default"


def test_an_explicit_advice_still_beats_the_advisor_and_neither_lowers():
    base = AuthorizationPolicy(policy_id="p", version="1", default_required=DeciderClass.M)
    scorer = EscalationScorer(policy(), history=[novelty_key(call())])
    effective = EffectivePolicy.of(base, advisor=scorer.advise)
    assert effective.required_for(call(), advice=DeciderClass.H).cls is DeciderClass.H
    assert effective.required_for(call(), advice=DeciderClass.D).cls is DeciderClass.M


def test_a_policy_must_name_every_side_effect_and_order_its_thresholds():
    with pytest.raises(ValidationError, match="must name exactly"):
        policy(side_effect_weights={"mutating": 1.0})
    with pytest.raises(ValidationError, match="must not be below"):
        policy(model_at=5.0, human_at=1.0)
    with pytest.raises(ValidationError, match="negative"):
        policy(side_effect_weights={**WEIGHTS, "mutating": -1.0})
    with pytest.raises(ValidationError):
        policy(forced=["nonsense"])
    assert policy().digest == policy().digest != policy(seed="t").digest
