import pytest

from nailong_agent_sdk.starter.skill_files import (
    discover_skills,
    load_skill_definition,
    parse_frontmatter,
    render_skill,
    split_arguments,
)


def make(root, name, header, body="Do it."):
    path = root / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(f"---\n{header}\n---\n{body}", encoding="utf-8")
    return path


@pytest.mark.parametrize(
    ("header", "description"),
    [
        ("description: >\n  first line\n  second line", "first line second line"),
        ("description: |\n  first line\n  second line", "first line\nsecond line"),
        ('description: "quoted: text"', "quoted: text"),
        ("description: Use when: the build fails", "Use when: the build fails"),
        ("description: d\nmetadata:\n  author: me\n  tags: [a, b]", "d"),
        ("description: [WIP] a draft", "[WIP] a draft"),
    ],
)
def test_common_ways_to_write_a_header_are_read(tmp_path, header, description):
    path = make(tmp_path, "deploy", header)
    assert load_skill_definition(path, "p").description == description


def test_values_stay_text_except_true_and_false():
    meta, body = parse_frontmatter("---\nv: 1.10\non: yes\nflag: true\nl: [a, 1]\n---\nx", "F")
    assert meta == {"v": "1.10", "on": "yes", "flag": True, "l": ["a", "1"]} and body == "x"


def test_a_header_that_expands_itself_is_not_expanded():
    text = "---\na: &a [x, x]\nb: [*a, *a]\n---\nbody"
    meta, _ = parse_frontmatter(text, "F")
    assert meta["b"] == ["*a", "*a"]


def test_one_bad_skill_is_reported_and_the_others_are_found(tmp_path):
    make(tmp_path, "good", "description: fine")
    bad = make(tmp_path, "bad", "name: bad")
    problems = []
    found = discover_skills([("project", tmp_path)], problems.append)
    assert [item.name for item in found] == ["good"]
    assert len(problems) == 1 and str(bad) in problems[0]
    assert problems[0].endswith("The skill was left out.")


def rendered(tmp_path, body, arguments=""):
    return render_skill(
        load_skill_definition(make(tmp_path, "s", "description: d", body), "p"), arguments
    )


def test_a_dollar_number_is_kept_when_no_argument_fills_it(tmp_path):
    body = "Run awk '{print $1}' and pay $10."
    assert "awk '{print $1}' and pay $10." in rendered(tmp_path, body)
    assert "one then $2" in rendered(tmp_path, "$1 then $2", "one")


def test_an_argument_that_names_a_placeholder_is_not_filled_again(tmp_path):
    assert "[$2] [b]" in rendered(tmp_path, "[$1] [$2]", "$2 b")


def test_an_apostrophe_or_a_windows_path_in_the_arguments_is_no_error(tmp_path):
    assert split_arguments("fix it, don't stop") == ["fix", "it,", "don't", "stop"]
    assert split_arguments('"two words" C:\\new\\file') == ["two words", "C:\\new\\file"]
    assert "don't stop" in rendered(tmp_path, "Task: $ARGUMENTS", "don't stop")
