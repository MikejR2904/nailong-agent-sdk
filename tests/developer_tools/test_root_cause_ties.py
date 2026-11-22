from nailong_agent_sdk.developer_tools.attribute_defect import DefectWriter
from nailong_agent_sdk.developer_tools.attribute_root_cause import (
    CauseBasis,
    CauseKind,
    RootCauseCandidate,
    _co_origins,
    _earliest,
    _primary,
    _ranked,
)


def written(run_id, call_id, minute):
    return DefectWriter(
        sequence=1,
        write_sequence=minute,
        occurrence_id=f"occ-{call_id}",
        written_at_utc=f"2026-11-22T10:{minute:02d}:00+00:00",
        sha256="0" * 64,
        agent_run_id=run_id,
        tool_call_id=call_id,
    )


def candidate(kind, subject, writer=None, basis=CauseBasis.CHECKED_EXACT, responsibility=None):
    return RootCauseCandidate(
        rank=1,
        kind=kind,
        basis=basis,
        subject=subject,
        run_id=None if writer is None else writer.agent_run_id,
        summary=subject,
        writer=writer,
        responsibility=responsibility,
    )


def test_two_independent_writes_with_equal_evidence_name_no_origin():
    ordered = _ranked(
        [
            candidate(CauseKind.DEFECTIVE_WRITE, "a.txt", written("r1", "c1", 1)),
            candidate(CauseKind.DEFECTIVE_WRITE, "b.txt", written("r2", "c2", 2)),
        ]
    )
    primary, reason = _primary(ordered, True)
    assert primary is None
    assert "2 different origins are equally supported" in reason
    assert "a.txt, b.txt" in reason


def test_two_findings_about_the_same_call_still_name_it():
    same = written("r1", "c1", 1)
    ordered = _ranked(
        [
            candidate(CauseKind.DEFECTIVE_WRITE, "a.txt", same),
            candidate(CauseKind.REQUIREMENT_VIOLATION, "a.txt#q1", same),
        ]
    )
    primary, _ = _primary(ordered, True)
    assert primary is not None and primary.writer.tool_call_id == "c1"


def test_write_time_does_not_break_a_tie_but_responsibility_does():
    first = candidate(CauseKind.NODE_FAILURE, "node:a", basis=CauseBasis.RECORDED)
    second = candidate(CauseKind.NODE_FAILURE, "node:b", basis=CauseBasis.RECORDED)
    assert _primary(_ranked([first, second]), True)[0] is None
    heavier = second.model_copy(update={"responsibility": 3.0})
    lighter = first.model_copy(update={"responsibility": 1.0})
    primary, _ = _primary(_ranked([lighter, heavier]), True)
    assert primary is not None and primary.subject == "node:b"


def test_a_deeper_origin_is_named_over_a_later_one():
    ordered = _ranked(
        [
            candidate(CauseKind.DEFECTIVE_RESULT, "late", written("r1", "c2", 2)),
            candidate(CauseKind.DEFECTIVE_WRITE, "early", written("r1", "c1", 1)),
        ]
    )
    primary, _ = _primary(ordered, True)
    assert primary is not None and primary.subject == "early"


def test_tied_origins_are_listed_as_co_origins_one_per_origin():
    same = written("r1", "c1", 1)
    ordered = _ranked(
        [
            candidate(CauseKind.DEFECTIVE_WRITE, "a.txt", same),
            candidate(CauseKind.REQUIREMENT_VIOLATION, "a.txt#q1", same),
            candidate(CauseKind.DEFECTIVE_WRITE, "b.txt", written("r2", "c2", 2)),
        ]
    )
    assert _primary(ordered, True)[0] is None
    assert sorted(item.subject for item in _co_origins(ordered)) == ["a.txt", "b.txt"]


def test_a_single_supported_origin_has_no_co_origins():
    ordered = _ranked([candidate(CauseKind.DEFECTIVE_WRITE, "a.txt", written("r1", "c1", 1))])
    assert _co_origins(ordered) == []


def test_the_earliest_write_is_found_whatever_its_kind():
    ordered = _ranked(
        [
            candidate(CauseKind.UPSTREAM_ORIGIN, "late-origin", written("r2", "c9", 9)),
            candidate(CauseKind.DEFECTIVE_RESULT, "early-result", written("r1", "c1", 1)),
            candidate(
                CauseKind.DEFECTIVE_WRITE,
                "unproven",
                written("r1", "c0", 0 + 1),
                basis=CauseBasis.CHECKED_ASSUMED,
            ),
        ]
    )
    assert _primary(ordered, True)[0].subject == "late-origin"
    assert _earliest(ordered).subject == "early-result"


def test_without_a_supported_write_there_is_no_earliest():
    node = candidate(CauseKind.NODE_FAILURE, "node:a", basis=CauseBasis.RECORDED)
    assert _earliest(_ranked([node])) is None
