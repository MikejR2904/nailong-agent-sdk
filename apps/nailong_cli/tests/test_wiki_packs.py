from __future__ import annotations

import re

import pytest

from nailong_cli import wiki_packs
from nailong_cli.wiki import MAX_PAGE_CHARS, Wiki
from nailong_cli.wiki_packs import install_pack, pack_names, pack_pages, pack_version
from tests.conftest import final, run_cli

LINK = re.compile(r"\[\[([^\]\n]+)\]\]")
TAG = re.compile(r"\[(?:V|R|S:[a-z0-9]+)\]")
SOURCE = re.compile(r"\[S:([a-z0-9]+)\]")
ENTRY = re.compile(r"^- `([a-z0-9]+)`: (.*)$", re.MULTILINE)
CONFIRMED = {
    "LINK-5": "synopsys/design-compiler-errors",
    "UID-58": "synopsys/design-compiler-errors",
    "CDFG-508": "cadence/genus-errors",
    "ELABUTL-124": "cadence/genus-errors",
    "IMPCCOPT-4082": "cadence/innovus-errors",
    "IMPVL-209": "cadence/innovus-errors",
    "IMPSP-9099": "cadence/innovus-errors",
    "URMI": "synopsys/vcs-errors",
    "CUVHNF": "cadence/xcelium-errors",
}


@pytest.fixture
def ic():
    return pack_pages("ic-design")


@pytest.fixture
def wiki(tmp_path):
    return Wiki(tmp_path / "wiki")


def test_the_ic_design_pack_ships_and_covers_every_stage(ic):
    assert pack_names() == ["ic-design"]
    assert len(ic) >= 55
    for folder in ("flow", "rtl", "verification", "debug", "synopsys", "cadence", "synthesis"):
        assert any(name.startswith(folder + "/") for name in ic), folder
    for folder in ("dft", "physical", "reference"):
        assert any(name.startswith(folder + "/") for name in ic), folder
    assert "start-here" in ic


def test_every_page_is_a_legal_wiki_page_with_a_title_and_fits_the_page_limit(ic, wiki):
    for name, text in ic.items():
        assert wiki._name(name) == name, name
        assert text.lstrip().startswith("# "), f"{name} has no title line"
        assert 0 < len(text.strip()) <= MAX_PAGE_CHARS, f"{name} is {len(text.strip())} characters"
        assert text.isascii(), f"{name} has non-ASCII characters"


def test_every_link_resolves_and_every_page_can_be_reached_from_the_start_page(ic):
    reached, frontier = set(), ["start-here"]
    while frontier:
        page = frontier.pop()
        if page in reached:
            continue
        reached.add(page)
        for target in {item.strip().lower() for item in LINK.findall(ic[page])}:
            assert target in ic, f"{page} links to {target}, which is not in the pack"
            frontier.append(target)
    assert reached == set(ic), sorted(set(ic) - reached)


def test_every_page_that_uses_a_confidence_tag_says_what_the_tags_mean(ic):
    legend = ic["start-here"]
    assert "`[V]`" in legend and "`[R]`" in legend and "`[S:key]`" in legend
    for name, text in ic.items():
        if name.endswith("-errors"):
            assert "confirmed" in text.lower(), f"{name} does not say what it confirmed"
        if TAG.search(text) and name != "start-here":
            lowered = text.lower()
            assert (
                "[[start-here]]" in text
                or "[[reference/bibliography]]" in text
                or "confirmed" in lowered
                or "recalled" in lowered
            ), name


def test_installing_creates_the_pages_and_a_second_install_changes_nothing(wiki, ic):
    first = install_pack(wiki, "ic-design")
    assert len(first["created"]) == len(ic) and not first["updated"] and not first["kept"]
    assert first["pages"] == len(ic) and first["version"] == pack_version(ic)
    assert set(wiki.names()) == set(ic)
    second = install_pack(wiki, "ic-design")
    assert len(second["unchanged"]) == len(ic) and not second["created"]
    index = (wiki._directory / "index.md").read_text(encoding="utf-8")
    assert all(f"[[{name}]]" in index for name in ic)
    assert wiki.read("start-here")["revision"] == 1


@pytest.mark.parametrize(("message", "page"), sorted(CONFIRMED.items()))
def test_a_message_id_from_a_log_finds_the_page_that_explains_it(wiki, message, page):
    install_pack(wiki, "ic-design")
    hits = [hit["page"] for hit in wiki.search(message)]
    assert page in hits[:3], (message, hits)


def test_a_page_someone_edited_is_kept_and_named_while_untouched_ones_are_updated(
    wiki, monkeypatch, ic
):
    install_pack(wiki, "ic-design")
    edited = "rtl/clock-reset-cdc"
    wiki.write(
        edited,
        wiki.read(edited)["text"] + "\nOur project uses a three-flop synchronizer.",
        "project rule",
        base_revision=wiki.revision(edited),
    )
    newer = dict(ic)
    newer[edited] = ic[edited] + "\nPack change to the edited page."
    newer["rtl/lint-and-static-checks"] = ic["rtl/lint-and-static-checks"] + "\nPack addition."
    monkeypatch.setattr(wiki_packs, "pack_pages", lambda pack: newer)
    result = install_pack(wiki, "ic-design")
    assert result["kept"] == [edited] and result["updated"] == ["rtl/lint-and-static-checks"]
    assert "three-flop synchronizer" in wiki.read(edited)["text"]
    assert "Pack addition." in wiki.read("rtl/lint-and-static-checks")["text"]
    assert wiki.read("rtl/lint-and-static-checks")["revision"] == 2


def test_a_page_that_already_exists_under_a_pack_name_is_not_overwritten(wiki):
    wiki.write("start-here", "# Our own start page\n\nNotes.", "mine")
    result = install_pack(wiki, "ic-design")
    assert (
        result["kept"] == ["start-here"] and "Our own start page" in wiki.read("start-here")["text"]
    )


def test_an_unknown_pack_is_refused_with_the_names_that_exist(wiki):
    with pytest.raises(ValueError, match=r'no built-in wiki pack "nope".*ic-design'):
        install_pack(wiki, "nope")


def test_the_session_command_lists_installs_and_searches_the_pack(project, home):
    count = len(pack_pages("ic-design"))
    _, out, _, _ = run_cli(
        project,
        home,
        [],
        final(),
        lines=(
            "/wiki packs\n/wiki install ic-design\n/wiki search IMPCCOPT-4082\n"
            "/wiki install\n/exit\n"
        ),
        interactive=True,
    )
    assert f"ic-design: {count} page(s)" in out
    assert f"{count} created, 0 updated, 0 unchanged, 0 kept" in out
    assert "cadence/innovus-errors" in out
    assert "Usage: /wiki install PACK" in out


def bibliography(ic):
    text = ic["reference/bibliography"]
    found = {}
    starts = [(match.start(), match.group(1)) for match in ENTRY.finditer(text)]
    for position, (start, key) in enumerate(starts):
        end = starts[position + 1][0] if position + 1 < len(starts) else len(text)
        found[key] = " ".join(text[start:end].split())
    return found


def test_every_source_tag_names_a_bibliography_entry_that_states_how_much_was_read(ic):
    entries = bibliography(ic)
    assert len(entries) >= 15
    for key, body in entries.items():
        assert re.search(r"Level: (full|excerpt|catalog)", body), f"{key} states no evidence level"
    used = {}
    for name, text in ic.items():
        for key in SOURCE.findall(text):
            if key == "key":
                continue
            used.setdefault(key, set()).add(name)
            assert key in entries, f"{name} cites [S:{key}], which the bibliography does not define"
    uncited = sorted(
        key
        for key in entries
        if key not in used and key not in {"bushnell2000", "bhasker2009", "kahng2022"}
    )
    assert uncited == [], f"bibliography entries nothing cites: {uncited}"


def test_the_verification_log_covers_every_correction_and_every_excerpt_level_source(ic):
    log = ic["reference/verification-log"]
    entries = bibliography(ic)
    assert "## Corrected" in log and "## Confirmed" in log and "## Not verified" in log
    for key, body in entries.items():
        if "Level: excerpt" in body:
            assert f"`{key}`" in log, (
                f"{key} is excerpt-level but missing from the verification log"
            )


def test_the_corrected_facts_stay_corrected(ic):
    fifo = " ".join(ic["rtl/clock-reset-cdc"].split())
    assert "non-power-of-two Gray sequence" not in fifo
    assert "a cycle late, never early" not in fifo
    assert "top two bits of the two pointers to differ" in fifo
    assert "no odd length exists" in fifo
    assert "removed late" in fifo and "never remove a flag early" in fifo
    assert "use nonblocking assignments for latches" in " ".join(
        ic["rtl/coding-guidelines"].split()
    )
