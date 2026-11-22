import json

import pytest

from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.tools.requirement_proposal import (
    GAP_CLASSES,
    MAX_PROPOSED_QUESTIONS_PER_CLASS,
    MAX_PROPOSED_REQUIREMENTS,
    catalog_from_criteria,
    propose_catalog,
)
from nailong_agent_sdk.tools.requirement_support import QuestionPolicy, SourceKind

REQUEST = "Write a welcome email for our new customers."


class Model:
    def __init__(self, stated, open_by_class=None, raw=None):
        self.stated = stated
        self.open_by_class = open_by_class or {}
        self.raw = raw or {}
        self.prompts = []

    def __call__(self, prompt):
        self.prompts.append(prompt)
        if "Split the request" in prompt:
            return self.raw.get("decomposition", json.dumps(self.stated))
        for name, description in GAP_CLASSES.items():
            if description in prompt:
                return self.raw.get(name, json.dumps(self.open_by_class.get(name, [])))
        raise AssertionError(f"unexpected prompt: {prompt[:60]}")


def proposal(model=None, **options):
    model = model or Model(
        ["write an email", "it welcomes", "the readers are new customers"],
        {"goals": ["what the company sells"], "terminology": ["what 'new' means"]},
    )
    return propose_catalog(REQUEST, model, catalog_id="welcome", **options), model


def test_the_request_is_split_into_requirements_and_each_gap_class_is_asked_once():
    result, model = proposal()
    assert len(model.prompts) == 1 + len(GAP_CLASSES)
    assert all(REQUEST in prompt for prompt in model.prompts)
    requirements = [item for item in result.items if item.kind == "requirement"]
    assert [item.id for item in requirements] == ["q1", "q2", "q3"]
    assert {item.source for item in requirements} == {SourceKind.DECOMPOSITION}


def test_open_questions_carry_their_gap_class_and_the_risk_list_source():
    result, _model = proposal()
    questions = [item for item in result.items if item.kind == "question"]
    assert [(item.id, item.gap_class) for item in questions] == [
        ("u1", "goals"),
        ("u2", "terminology"),
    ]
    assert {item.source for item in questions} == {SourceKind.RISK_LIST}


def test_the_proposal_is_tied_to_the_request_by_its_digest():
    result, _model = proposal()
    assert result.request_sha256 == sha256_hex(REQUEST) and result.catalog_id == "welcome"


def test_a_repeated_item_is_kept_once_ignoring_case_and_spacing():
    model = Model(["Write an email", "write   an EMAIL", "it welcomes"])
    result, _model = proposal(model)
    assert [item.text for item in result.items] == ["Write an email", "it welcomes"]


def test_a_question_already_stated_as_a_requirement_is_not_asked_again():
    model = Model(["write an email"], {"goals": ["Write an email"]})
    result, _model = proposal(model)
    assert [item.kind for item in result.items] == ["requirement"]


def test_a_model_answer_in_a_code_fence_is_accepted():
    model = Model([], raw={"decomposition": '```json\n["write an email"]\n```'})
    result, _model = proposal(model)
    assert [item.text for item in result.items] == ["write an email"]


def test_an_answer_that_is_not_json_is_refused_naming_the_answer_and_where_it_began():
    model = Model([], raw={"decomposition": "Sure! Here are the requirements: 1. email"})
    with pytest.raises(ValueError, match=r"answer for the decomposition is not JSON.*began 'Sure!"):
        proposal(model)


def test_an_answer_that_is_not_an_array_of_strings_is_refused():
    model = Model([], raw={"goals": '{"a": 1}'})
    with pytest.raises(ValueError, match='answer for the "goals" gap class must be a JSON array'):
        proposal(model)
    model = Model([], raw={"decomposition": "[1, 2]"})
    with pytest.raises(ValueError, match="must be a JSON array of strings"):
        proposal(model)


def test_too_many_requirements_are_refused_rather_than_silently_cut():
    many = [f"requirement {index}" for index in range(MAX_PROPOSED_REQUIREMENTS + 1)]
    with pytest.raises(ValueError, match=f"at most {MAX_PROPOSED_REQUIREMENTS} are accepted"):
        proposal(Model(many))


def test_too_many_questions_in_one_class_are_refused():
    many = [f"question {index}" for index in range(MAX_PROPOSED_QUESTIONS_PER_CLASS + 1)]
    with pytest.raises(ValueError, match='the "premises" gap class lists 11 items'):
        proposal(Model(["x"], {"premises": many}))


def test_an_empty_request_is_refused():
    with pytest.raises(ValueError, match="The request is empty"):
        propose_catalog("   ", Model([]), catalog_id="x")


def test_blank_items_are_dropped_and_an_empty_answer_gives_no_item():
    result, _model = proposal(Model(["", "   ", "write an email"]))
    assert [item.text for item in result.items] == ["write an email"]


def test_a_custom_gap_class_set_is_used():
    seen = []

    def ask(prompt):
        seen.append(prompt)
        return "[]" if "Split the request" not in prompt else '["x"]'

    propose_catalog(REQUEST, ask, catalog_id="c", gap_classes={"tone": "the tone of voice"})
    assert len(seen) == 2 and "the tone of voice" in seen[1]


def test_approving_turns_the_chosen_items_into_a_catalog_naming_the_approver():
    result, _model = proposal()
    catalog = result.approve(
        requirement_ids=["q1", "q3"], question_ids=["u1"], approved_by="lead.engineer"
    )
    assert [item.id for item in catalog.requirements] == ["q1", "q3"]
    assert {item.approved_by for item in (*catalog.requirements, *catalog.questions)} == {
        "lead.engineer"
    }
    assert catalog.request_sha256 == sha256_hex(REQUEST)


def test_an_approved_question_must_be_asked_unless_a_policy_says_otherwise():
    result, _model = proposal()
    catalog = result.approve(
        requirement_ids=["q1"],
        question_ids=["u1", "u2"],
        approved_by="lead",
        policies={"u2": QuestionPolicy.MAY_ASSUME},
    )
    assert [item.policy for item in catalog.questions] == [
        QuestionPolicy.MUST_ASK,
        QuestionPolicy.MAY_ASSUME,
    ]


def test_an_item_that_was_not_approved_is_not_in_the_catalog():
    result, _model = proposal()
    catalog = result.approve(requirement_ids=["q1"], question_ids=[], approved_by="lead")
    assert [item.id for item in catalog.requirements] == ["q1"] and catalog.questions == []


def test_approving_an_unknown_id_names_the_valid_ones():
    result, _model = proposal()
    with pytest.raises(ValueError, match=r"No proposed item has the id\(s\) \['q9'\]"):
        result.approve(requirement_ids=["q9"], question_ids=[], approved_by="lead")


def test_a_question_cannot_be_approved_as_a_requirement():
    result, _model = proposal()
    with pytest.raises(ValueError, match=r"Item\(s\) \['u1'\] were proposed as something other"):
        result.approve(requirement_ids=["u1"], question_ids=[], approved_by="lead")


def test_a_policy_for_a_question_that_was_not_approved_is_refused():
    result, _model = proposal()
    with pytest.raises(ValueError, match="Policies are given for questions that were not approved"):
        result.approve(
            requirement_ids=["q1"],
            question_ids=[],
            approved_by="lead",
            policies={"u1": QuestionPolicy.MAY_ASSUME},
        )


def test_an_approval_without_a_requirement_is_refused_by_the_catalog():
    result, _model = proposal()
    with pytest.raises(ValueError, match="requirements"):
        result.approve(requirement_ids=[], question_ids=["u1"], approved_by="lead")


def test_the_approver_must_be_named():
    result, _model = proposal()
    with pytest.raises(ValueError, match="approved_by must be 1 to 128 non-blank characters"):
        result.approve(requirement_ids=["q1"], question_ids=[], approved_by="  ")


def test_owner_criteria_become_a_catalog_without_a_model():
    catalog = catalog_from_criteria(
        REQUEST,
        ["write an email", "it welcomes"],
        catalog_id="welcome",
        approved_by="owner",
        questions=[("what does the company sell", QuestionPolicy.MUST_ASK)],
    )
    assert [item.source for item in catalog.requirements] == [SourceKind.ACCEPTANCE_CRITERIA] * 2
    assert catalog.questions[0].id == "u1" and catalog.questions[0].approved_by == "owner"


def test_owner_criteria_cannot_be_empty():
    with pytest.raises(ValueError, match="Acceptance criteria are empty"):
        catalog_from_criteria(REQUEST, [], catalog_id="x", approved_by="owner")
