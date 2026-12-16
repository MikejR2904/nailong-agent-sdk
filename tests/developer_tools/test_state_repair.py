import pytest

from nailong_agent_sdk.agent.verification import VerificationDecision, VerificationStatus
from nailong_agent_sdk.developer_tools.state_repair import (
    RepairStatus,
    StateRepair,
    assess_state_repairs,
)
from nailong_agent_sdk.memory.context_projection import FileToolResultJournal
from nailong_agent_sdk.tools.artifacts import ArtifactStore
from tests.developer_tools.test_attribute_root_cause import journal_call, writer

SUFFICIENT, NOT_SUFFICIENT, UNKNOWN = (
    RepairStatus.SUFFICIENT,
    RepairStatus.NOT_SUFFICIENT,
    RepairStatus.UNKNOWN,
)


def gate(state):
    return all(b"BAD" not in content for content in state.values())


class Records:
    def __init__(self, root):
        self.root = root
        self.store = ArtifactStore(root)
        self.journal = FileToolResultJournal(root)
        self.count = 0

    def _id(self):
        self.count += 1
        return f"w{self.count}"

    def write(self, path, text, run="r1", journaled=True):
        call_id = self._id()
        if journaled:
            journal_call(
                self.journal, run, call_id, "write_draft", {"path": path, "content": text}, {}
            )
        return self.store.write_text(path, text, manifest=writer(run, call_id))

    def edit(self, path, old, new, run="r1"):
        call_id = self._id()
        journal_call(
            self.journal,
            run,
            call_id,
            "edit_draft",
            {"path": path, "old_text": old, "new_text": new},
            {},
        )
        current = self.store.read_text(self.store.history(path)[-1].artifact_id)
        return self.store.write_text(
            path, current.replace(old, new, 1), manifest=writer(run, call_id)
        )

    def assess(self, **options):
        options.setdefault("is_defective", HAS_NO_BAD_DEFECT)
        return assess_state_repairs(self.root, self.root, "r1", gate, **options)


def HAS_NO_BAD_DEFECT(content, version):
    return b"BAD" in content


@pytest.fixture
def records(tmp_path):
    return Records(tmp_path)


def test_restoring_the_last_clean_version_makes_the_gate_pass(records):
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    report = records.assess()
    assert report.control is VerificationStatus.FAIL
    (outcome,) = report.outcomes
    assert outcome.status is SUFFICIENT and outcome.gate is VerificationStatus.PASS
    assert report.minimal_sufficient == [
        [StateRepair(path="out.txt", replaced_sequence=2, with_sequence=1)]
    ]
    assert "1 minimal set(s)" in report.summary


def test_a_later_full_overwrite_that_brings_the_defect_back_makes_the_repair_insufficient(records):
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    records.write("out.txt", "BAD again")
    outcomes = records.assess().outcomes
    outcome = outcomes[0]
    assert outcome.status is NOT_SUFFICIENT and outcome.gate is VerificationStatus.FAIL
    assert outcomes[1].repairs[0].replaced_sequence == 3 and outcomes[1].status is SUFFICIENT


def test_later_edits_of_the_path_are_replayed_on_the_restored_content(records):
    records.write("out.txt", "alpha beta")
    records.write("out.txt", "alpha BAD")
    records.edit("out.txt", "alpha", "omega")
    outcome = records.assess().outcomes[0]
    assert outcome.status is SUFFICIENT


def test_an_edit_that_needs_what_was_replaced_cannot_be_replayed(records):
    records.write("out.txt", "x ok")
    records.write("out.txt", "x BAD")
    records.edit("out.txt", "BAD", "BAD2")
    outcome = records.assess().outcomes[0]
    assert outcome.status is UNKNOWN and outcome.gate is None
    assert "depended on what was replaced" in outcome.reasons[0]


def test_a_later_version_the_journal_does_not_reproduce_makes_replay_unfaithful(records):
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    records.store.write_text("out.txt", "BAD other", manifest=writer("r1", "w2"))
    outcome = records.assess().outcomes[0]
    assert outcome.status is UNKNOWN and "does not reproduce it" in outcome.reasons[0]


def test_a_later_version_with_no_journaled_call_cannot_be_replayed(records):
    records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    records.write("out.txt", "BAD more", journaled=False)
    outcome = records.assess().outcomes[0]
    assert outcome.status is UNKNOWN and "has no journaled call" in outcome.reasons[0]


def test_a_read_followed_by_a_write_means_the_state_result_cannot_be_trusted(records):
    records.write("out.txt", "good")
    bad = records.write("out.txt", "BAD value")
    journal_call(records.journal, "r2", "x1", "read_artifact", {"artifact_id": bad.artifact_id}, {})
    journal_call(
        records.journal, "r2", "x2", "write_draft", {"path": "report.txt", "content": "r"}, {}
    )
    outcome = records.assess().outcomes[0]
    assert outcome.status is UNKNOWN and outcome.gate is VerificationStatus.PASS
    assert outcome.downstream[0].run_id == "r2" and outcome.downstream[0].later_writes == ["x2"]
    assert "may not hold" in outcome.reasons[0]


def test_a_read_that_no_write_followed_does_not_block_the_answer(records):
    records.write("out.txt", "good")
    bad = records.write("out.txt", "BAD value")
    journal_call(records.journal, "r2", "x1", "read_artifact", {"artifact_id": bad.artifact_id}, {})
    outcome = records.assess().outcomes[0]
    assert outcome.status is SUFFICIENT


def test_a_read_of_an_earlier_version_is_not_downstream_of_the_repair(records):
    good = records.write("out.txt", "good")
    records.write("out.txt", "BAD value")
    journal_call(
        records.journal, "r2", "x1", "read_artifact", {"artifact_id": good.artifact_id}, {}
    )
    journal_call(records.journal, "r2", "x2", "write_draft", {"path": "z.txt", "content": "r"}, {})
    outcome = records.assess().outcomes[0]
    assert outcome.status is SUFFICIENT


def test_a_gate_that_already_passes_leaves_nothing_to_repair(records):
    records.write("out.txt", "good")
    report = records.assess()
    assert report.control is VerificationStatus.PASS and report.outcomes == []
    assert "no failure for a repair to explain" in report.summary


def test_two_independent_defects_need_both_repairs_and_the_pair_is_the_minimal_set(records):
    for path in ("a.txt", "b.txt"):
        records.write(path, "good")
        records.write(path, "BAD")
    report = records.assess()
    singles = [item for item in report.outcomes if len(item.repairs) == 1]
    pairs = [item for item in report.outcomes if len(item.repairs) == 2]
    assert [item.status for item in singles] == [NOT_SUFFICIENT, NOT_SUFFICIENT]
    assert [item.status for item in pairs] == [SUFFICIENT]
    assert [[r.path for r in family] for family in report.minimal_sufficient] == [
        ["a.txt", "b.txt"]
    ]


def test_a_pair_containing_a_sufficient_member_is_not_tried(records):
    records.write("a.txt", "good")
    records.write("a.txt", "BAD")
    records.write("b.txt", "good")
    records.write("b.txt", "BAD")
    seen = []

    def one_defect_is_enough(state):
        seen.append(dict(state))
        return b"BAD" not in state["a.txt"]

    report = assess_state_repairs(
        records.root, records.root, "r1", one_defect_is_enough, is_defective=HAS_NO_BAD_DEFECT
    )
    assert [len(item.repairs) for item in report.outcomes] == [1, 1]
    assert [[r.path for r in family] for family in report.minimal_sufficient] == [["a.txt"]]


def test_a_path_defective_from_its_first_version_has_no_clean_version_to_restore(records):
    records.write("out.txt", "BAD")
    report = records.assess()
    assert report.candidates == [] and "no clean one to restore" in report.skipped[0]
    assert "no repair to try" in report.summary


def test_explicit_repairs_can_name_any_earlier_version(records):
    records.write("out.txt", "good")
    records.write("out.txt", "BAD one")
    records.write("out.txt", "BAD two")
    report = assess_state_repairs(
        records.root,
        records.root,
        "r1",
        gate,
        repairs=[StateRepair(path="out.txt", replaced_sequence=3, with_sequence=1)],
    )
    assert report.outcomes[0].status is SUFFICIENT


def test_a_repair_naming_a_version_that_does_not_exist_is_unknown(records):
    records.write("out.txt", "BAD")
    report = assess_state_repairs(
        records.root,
        records.root,
        "r1",
        gate,
        repairs=[StateRepair(path="out.txt", replaced_sequence=1, with_sequence=9)],
    )
    assert (
        report.outcomes[0].status is UNKNOWN
        and "no version with sequence 9" in (report.outcomes[0].reasons[0])
    )


@pytest.mark.parametrize(
    ("result", "expected"),
    [
        (True, SUFFICIENT),
        (VerificationStatus.PASS, SUFFICIENT),
        (VerificationDecision(True), SUFFICIENT),
        (VerificationStatus.UNKNOWN, UNKNOWN),
    ],
)
def test_a_gate_may_answer_with_a_bool_a_status_or_a_decision(records, result, expected):
    records.write("out.txt", "good")
    records.write("out.txt", "BAD")
    answers = iter([False, result])
    report = assess_state_repairs(
        records.root,
        records.root,
        "r1",
        lambda state: next(answers),
        is_defective=HAS_NO_BAD_DEFECT,
    )
    assert report.outcomes[0].status is expected


def test_the_same_restoration_given_twice_is_refused(records):
    records.write("out.txt", "good")
    records.write("out.txt", "BAD")
    repair = StateRepair(path="out.txt", replaced_sequence=2, with_sequence=1)
    with pytest.raises(ValueError, match="given twice"):
        records.assess(repairs=[repair, repair])


def test_several_versions_of_one_path_are_alternatives_and_are_never_paired(records):
    records.write("out.txt", "good")
    records.write("out.txt", "BAD one")
    records.write("out.txt", "BAD two")
    report = records.assess()
    assert [item.repairs[0].replaced_sequence for item in report.outcomes] == [2, 3]
    assert all(len(item.repairs) == 1 for item in report.outcomes)
    assert [item.status for item in report.outcomes] == [NOT_SUFFICIENT, SUFFICIENT]


def test_the_options_are_checked(records):
    records.write("out.txt", "good")
    with pytest.raises(ValueError, match="max_size"):
        records.assess(max_size=3)
    with pytest.raises(ValueError, match="either the repairs"):
        assess_state_repairs(records.root, records.root, "r1", gate)
