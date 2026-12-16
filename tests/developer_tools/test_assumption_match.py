import itertools
import json

from nailong_agent_sdk.developer_tools import ModelExtractor, run_panel
from nailong_agent_sdk.developer_tools.assumption_audit import (
    DeclaredAssumption,
    PanelCandidate,
    audit_assumptions,
)
from nailong_agent_sdk.developer_tools.assumption_match import (
    Coverage,
    Features,
    Layer,
    MatchThresholds,
    cluster,
    containment,
    judge,
    stem,
    tokens,
)
from nailong_agent_sdk.developer_tools.typed_values import extract_values
from tests.developer_tools.test_assumption_audit import REQUEST, atoms

BARS = MatchThresholds()


def finding(text, *, atom=None, canonical=None, slot=None, literal=None):
    return Features(
        tokens=tokens(literal or text), canonical=canonical, atom=atom, slot=slot, literal=literal
    )


def test_a_plural_or_past_tense_still_matches():
    assert stem("regions") == "region" and stem("chosen") == "chosen" and stem("use") == "use"
    assert containment(tokens("the regions were summed"), tokens("a region was summed")) == 1.0


def test_a_word_with_a_silent_e_meets_its_plural_and_past_tense():
    assert len({stem(word) for word in ("share", "shares", "shared", "sharing")}) == 1
    assert stem("place") == stem("places") and stem("name") == stem("names")
    assert stem("use") == "use" and stem("regions") == "region"
    declared = "Shares are expressed as a decimal fraction, not a percentage."
    found = "The output represents the share as a decimal rather than a percentage or fraction."
    assert containment(tokens(found), tokens(declared)) >= 0.5


def test_findings_group_the_same_whatever_order_they_arrive_in():
    items = [
        finding("tie goes east", atom="a#1"),
        finding("a tie breaks to the east", atom="a#1"),
        finding("tone is formal", atom="b#1"),
        finding("formal tone used", atom="b#1"),
        finding("something else entirely", atom="c#1"),
    ]
    expected = {frozenset({0, 1}), frozenset({2, 3}), frozenset({4})}
    for order in itertools.permutations(range(len(items))):
        shuffled = [items[i] for i in order]
        found = {frozenset(order[i] for i in members) for members in cluster(shuffled, BARS)}
        assert found == expected


def test_one_value_groups_across_atoms_and_two_values_of_a_kind_never_do():
    same = [
        finding("x", atom="a#1", canonical="date:2026-03-03"),
        finding("y", atom="b#2", canonical="date:2026-03-03"),
    ]
    assert cluster(same, BARS) == [[0, 1]]
    apart = [
        finding("same words here", canonical="date:2026-03-03"),
        finding("same words here", canonical="date:2026-03-04"),
    ]
    assert cluster(apart, BARS) == [[0], [1]]
    other_atoms = [finding("same words here", atom="a#1"), finding("same words here", atom="b#1")]
    assert cluster(other_atoms, BARS) == [[0], [1]]


def test_the_panel_does_not_depend_on_the_order_of_the_extractors():
    first = ModelExtractor(
        "a",
        lambda p: json.dumps([{"atom": "facts.json#/link", "statement": "East shop link chosen."}]),
    )
    second = ModelExtractor(
        "b",
        lambda p: json.dumps(
            [{"atom": "facts.json#/link", "statement": "The East shop link was chosen."}]
        ),
    )
    forward = run_panel([first, second], REQUEST, atoms(), [])
    backward = run_panel([second, first], REQUEST, atoms(), [])
    assert [g.model_dump() for g in forward] == [g.model_dump() for g in backward]
    assert forward[0].found_by == ["a", "b"]


def test_a_declaration_that_states_the_value_covers_by_value():
    verdict = judge(
        "The fee is 1200 USD.", finding("fee", canonical="money:USD 1200", slot="fee"), BARS
    )
    assert verdict.coverage is Coverage.COVERED and verdict.layer is Layer.VALUE
    by_literal = judge(
        "It links to https://shop.example/east.",
        finding("l", literal="https://shop.example/east"),
        BARS,
    )
    assert by_literal.layer is Layer.VALUE


def test_a_declaration_that_names_the_slot_and_states_another_value_conflicts():
    found = finding("East total 120", canonical="number:120", slot="East")
    verdict = judge("The East total is assumed to be 100.", found, BARS)
    assert verdict.coverage is Coverage.CONFLICT and verdict.declared_values == ["number:100"]
    unrelated = judge("The West total is assumed to be 100.", found, BARS)
    assert unrelated.coverage is Coverage.NONE


def test_naming_the_slot_lowers_the_bar_for_the_words():
    found = finding("tie region choice", slot="region")
    body = "Which region wins is decided by the larger total."
    assert judge(body, found, BARS).layer is Layer.SLOT
    assert judge(body, finding("tie region choice"), BARS).coverage is Coverage.NONE
    assert judge("the tie breaker choice region", found, BARS).layer is Layer.SLOT
    assert (
        judge("tie breaker choice region", finding("tie region choice"), BARS).layer is Layer.WORDS
    )


def test_a_conflicting_declaration_is_reported_and_does_not_cover():
    declared = DeclaredAssumption(
        id="a1", resolves="u1", text="East total is assumed to be 100.", source="support"
    )
    group = PanelCandidate(
        statement='The output states number "120" in "East".',
        found_by=["rules"],
        families=["rules"],
        literal="120",
        canonical="number:120",
        slot="East",
    )
    audit = audit_assumptions([declared], [group], extractors=["rules"], consensus=1)
    (clash,) = audit.conflicts
    assert (
        clash.assumption_id == "a1"
        and clash.found_value == "120"
        and clash.declared_values == ["number:100"]
    )
    assert audit.undeclared[0].conflicts_with == ["a1"] and audit.agent_recall == 0.0
    assert "1 conflict" in audit.summary


def test_a_threshold_object_overrides_the_single_number():
    declared = DeclaredAssumption(
        id="a1", resolves="u1", text="tie goes east wins", source="support"
    )
    group = PanelCandidate(statement="tie goes west region", found_by=["m"], families=["m"])
    loose = audit_assumptions([declared], [group], extractors=["m"], consensus=1, threshold=0.3)
    strict = audit_assumptions([declared], [group], extractors=["m"], consensus=1, threshold=0.9)
    assert loose.undeclared == [] and len(strict.undeclared) == 1
    forced = audit_assumptions(
        [declared],
        [group],
        extractors=["m"],
        consensus=1,
        threshold=0.9,
        thresholds=MatchThresholds(coverage=0.3),
    )
    assert forced.undeclared == []
    assert extract_values("x") == []
