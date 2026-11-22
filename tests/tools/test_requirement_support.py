import json
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from nailong_agent_sdk.foundations.hashing import sha256_hex
from nailong_agent_sdk.tools.requirement_support import (
    CATALOG_DIRECTORY,
    MAX_ATOMS,
    Atom,
    AtomSupport,
    OpenQuestion,
    QuestionPolicy,
    Requirement,
    RequirementCatalog,
    SourceKind,
    SupportDeclaration,
    freeze_catalog,
    load_frozen_catalog,
    segment,
    validate_declaration,
)

REQUEST = sha256_hex("write a welcome email for new customers")


def requirement(identifier="q1", **fields):
    return Requirement(
        id=identifier, text="write an email", source=SourceKind.ACCEPTANCE_CRITERIA, **fields
    )


def question(identifier="u1", policy=QuestionPolicy.MUST_ASK):
    return OpenQuestion(
        id=identifier, text="what does the company sell", policy=policy, source=SourceKind.RISK_LIST
    )


def catalog(**fields):
    base = {
        "catalog_id": "welcome",
        "request_sha256": REQUEST,
        "requirements": [requirement("q1"), requirement("q2")],
        "questions": [question("u1")],
    }
    return RequirementCatalog(**{**base, **fields})


def ids(atoms):
    return [atom.atom_id for atom in atoms]


def texts(atoms):
    return [atom.text for atom in atoms]


def test_the_digest_follows_the_content_and_ignores_nothing():
    first, same = catalog(), catalog()
    other = catalog(requirements=[requirement("q1"), requirement("q3")])
    assert first.digest == same.digest and first.digest != other.digest


def test_ids_must_be_distinct_across_requirements_and_questions():
    with pytest.raises(ValidationError, match=r"repeated: \['q1'\]"):
        catalog(questions=[question("q1")])


def test_the_word_none_is_reserved():
    with pytest.raises(ValidationError, match="reserved for atoms that serve nothing"):
        catalog(requirements=[requirement("none")])


@pytest.mark.parametrize("bad", ["1q", "q 1", "", "q" * 65, "q/1"])
def test_an_id_must_be_a_short_identifier(bad):
    with pytest.raises(ValidationError):
        requirement(bad)


def test_a_catalog_needs_at_least_one_requirement():
    with pytest.raises(ValidationError):
        catalog(requirements=[])


def test_lookup_finds_a_requirement_or_a_question_by_id():
    built = catalog()
    assert built.requirement("q2").id == "q2" and built.requirement("u1") is None
    assert built.question("u1").policy is QuestionPolicy.MUST_ASK and built.question("q1") is None


def test_freezing_stores_the_catalog_with_its_digest_and_time(tmp_path):
    when = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
    frozen = freeze_catalog(tmp_path, "run-1", catalog(), now=when)
    assert frozen.digest == catalog().digest and frozen.frozen_at == when.isoformat()
    assert (tmp_path / CATALOG_DIRECTORY).is_dir()
    assert load_frozen_catalog(tmp_path, "run-1") == frozen


def test_freezing_the_same_catalog_again_returns_the_first_record(tmp_path):
    first = freeze_catalog(tmp_path, "run-1", catalog(), now=datetime(2026, 1, 1, tzinfo=UTC))
    again = freeze_catalog(tmp_path, "run-1", catalog(), now=datetime(2027, 1, 1, tzinfo=UTC))
    assert again.frozen_at == first.frozen_at


def test_a_different_catalog_cannot_replace_a_frozen_one(tmp_path):
    freeze_catalog(tmp_path, "run-1", catalog())
    other = catalog(requirements=[requirement("q9")])
    with pytest.raises(ValueError, match="already frozen with catalog digest"):
        freeze_catalog(tmp_path, "run-1", other)


def test_a_run_with_no_frozen_catalog_loads_as_none(tmp_path):
    assert load_frozen_catalog(tmp_path, "run-1") is None


def test_an_edited_stored_catalog_is_refused_and_names_the_path(tmp_path):
    freeze_catalog(tmp_path, "run-1", catalog())
    path = next((tmp_path / CATALOG_DIRECTORY).glob("*.json"))
    path.write_text(
        path.read_text("utf-8").replace("write an email", "send a lot of email"), "utf-8"
    )
    with pytest.raises(ValueError, match="altered after it was frozen"):
        load_frozen_catalog(tmp_path, "run-1")


def test_a_run_id_that_is_not_a_safe_file_name_still_freezes(tmp_path):
    freeze_catalog(tmp_path, "run/with:odd*chars", catalog())
    assert load_frozen_catalog(tmp_path, "run/with:odd*chars") is not None


def test_json_is_cut_into_one_atom_per_leaf_addressed_by_pointer():
    atoms = segment("facts.json", b'{"East": 120, "West": {"total": 80, "tags": ["a", "b"]}}')
    assert ids(atoms) == ["/East", "/West/total", "/West/tags/0", "/West/tags/1"]
    assert texts(atoms) == ["120", "80", '"a"', '"b"']


def test_a_json_key_with_a_slash_or_tilde_is_escaped_in_the_pointer():
    atoms = segment("x.json", b'{"a/b": 1, "c~d": 2}')
    assert ids(atoms) == ["/a~1b", "/c~0d"]


def test_a_scalar_json_document_is_one_atom_at_the_root():
    assert ids(segment("x.json", b"42")) == ["/"]


def test_invalid_json_cannot_be_cut():
    assert segment("x.json", b'{"a": ') is None


def test_csv_is_cut_into_one_atom_per_non_empty_cell_named_by_row_and_column():
    atoms = segment("sales.csv", b"month,region,amount\n2026-01,east,120\n2026-02,,80\n")
    assert ids(atoms) == ["1:month", "1:region", "1:amount", "2:month", "2:amount"]


def test_csv_with_a_repeated_header_falls_back_to_column_numbers():
    atoms = segment("x.csv", b"a,a\n1,2\n")
    assert ids(atoms) == ["1:col1", "1:col2"]


def test_an_empty_csv_has_no_atoms():
    assert segment("x.csv", b"") == []


def test_prose_is_cut_into_sentences_numbered_by_paragraph():
    text = b"Welcome aboard! Thanks for subscribing to our software.\n\nLog in at the link below."
    atoms = segment("mail.txt", text)
    assert ids(atoms) == ["p1.1", "p1.2", "p2.1"]
    assert texts(atoms)[1] == "Thanks for subscribing to our software."


def test_a_wrapped_paragraph_is_one_sentence_not_two_lines():
    atoms = segment("a.md", b"This sentence is wrapped\nover two lines.\n")
    assert texts(atoms) == ["This sentence is wrapped over two lines."]


def test_headings_list_items_and_key_value_lines_are_their_own_atoms():
    text = b"# Title\n\n- first item\n- second item\n\nTOTAL: 200\nTOP: East\n"
    atoms = segment("a.md", text)
    assert texts(atoms) == ["# Title", "- first item", "- second item", "TOTAL: 200", "TOP: East"]


def test_code_fences_and_table_separators_are_not_atoms():
    text = b"```\n| a | b |\n|---|---|\n| 1 | 2 |\n---\n"
    atoms = segment("a.md", text)
    assert texts(atoms) == ["| a | b |", "| 1 | 2 |"]


def test_summary_line_with_semicolons_is_one_atom():
    assert texts(segment("summary.txt", b"TOTAL=200;TOP=East\n")) == ["TOTAL=200;TOP=East"]


def test_bytes_that_are_not_utf8_cannot_be_cut():
    assert segment("blob.bin", b"\xff\xfe\x00") is None


def test_more_atoms_than_the_limit_cannot_be_cut():
    many = json.dumps(list(range(MAX_ATOMS + 1))).encode()
    assert segment("big.json", many) is None
    assert len(segment("ok.json", json.dumps(list(range(MAX_ATOMS))).encode())) == MAX_ATOMS


def test_segmentation_is_deterministic():
    content = b"One. Two. Three.\n\n- four\n"
    assert segment("a.md", content) == segment("a.md", content)


def declaration(entries=(), assumptions=()):
    return SupportDeclaration.model_validate(
        {"artifact_id": "a" * 64, "entries": list(entries), "assumptions": list(assumptions)}
    )


ATOMS = [Atom(atom_id="p1.1", text="x"), Atom(atom_id="p1.2", text="y")]


def test_a_well_formed_declaration_is_accepted():
    built = declaration(
        entries=[{"atom": "p1.1", "support": ["q1"]}, {"atom": "p1.2", "support": ["a1", "q2"]}],
        assumptions=[{"id": "a1", "resolves": "u1", "text": "software"}],
    )
    validate_declaration(built, catalog(), ATOMS)


def test_an_atom_that_is_not_in_the_artifact_is_named_with_the_real_ones():
    built = declaration(entries=[{"atom": "p9.9", "support": ["q1"]}])
    with pytest.raises(ValueError, match=r"Atoms \['p9.9'\] are not in this artifact.*p1.1"):
        validate_declaration(built, catalog(), ATOMS)


def test_support_must_name_a_requirement_or_a_declared_assumption():
    built = declaration(entries=[{"atom": "p1.1", "support": ["q7"]}])
    with pytest.raises(
        ValueError, match=r"lists support \['q7'\].*requirements are \['q1', 'q2'\]"
    ):
        validate_declaration(built, catalog(), ATOMS)


def test_an_assumption_must_resolve_an_open_question_of_the_catalog():
    built = declaration(assumptions=[{"id": "a1", "resolves": "u9", "text": "t"}])
    with pytest.raises(ValueError, match=r'resolves "u9".*questions are \[\'u1\'\]'):
        validate_declaration(built, catalog(), ATOMS)


def test_an_assumption_id_cannot_reuse_a_catalog_id():
    built = declaration(assumptions=[{"id": "q1", "resolves": "u1", "text": "t"}])
    with pytest.raises(ValueError, match="already a requirement or question id"):
        validate_declaration(built, catalog(), ATOMS)


def test_none_cannot_be_listed_next_to_other_support():
    with pytest.raises(ValidationError, match='lists "none" next to other support'):
        AtomSupport(atom="p1.1", support=["none", "q1"])


def test_an_atom_cannot_be_declared_twice():
    with pytest.raises(ValidationError, match=r"declared more than once: \['p1.1'\]"):
        declaration(
            entries=[{"atom": "p1.1", "support": ["q1"]}, {"atom": "p1.1", "support": ["q2"]}]
        )


def test_an_assumption_id_cannot_be_declared_twice():
    twice = {"id": "a1", "resolves": "u1", "text": "t"}
    with pytest.raises(ValidationError, match=r"Assumption ids declared more than once"):
        declaration(assumptions=[twice, twice])
