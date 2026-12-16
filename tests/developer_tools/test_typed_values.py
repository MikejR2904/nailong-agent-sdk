from decimal import Decimal

from nailong_agent_sdk.developer_tools import RuleExtractor, extract_values
from nailong_agent_sdk.developer_tools.typed_values import (
    ValueClosure,
    closure_of,
    normalise_url,
    slot_of,
)
from nailong_agent_sdk.tools.requirement_support import Atom

REQUEST = "Total the sales."


def keys(text, **fields):
    return {item.key for item in extract_values(text, **fields)}


def test_two_spellings_of_an_amount_are_one_value():
    spellings = ["$1,200", "1200 USD", "1.2k USD"]
    assert {next(iter(keys(text))) for text in spellings} == {"money:USD 1200"}
    assert keys("$1,200") == {"money:USD 1200"}
    assert keys("12%") == keys("12 percent") == {"percent:12"}
    assert keys("3 million") == keys("3M") == {"number:3000000"}
    assert keys("1,837,603") == keys("1837603")


def test_dates_are_compared_as_dates_and_their_digits_are_not_numbers():
    spellings = ["March 3, 2026", "3rd March 2026", "Mar 3 2026", "2026-03-03"]
    assert {next(iter(keys(text))) for text in spellings} == {"date:2026-03-03"}
    assert keys("2026-03-03") == {"date:2026-03-03"}
    assert "date:2026-02-30" not in keys("2026-02-30")


def test_addresses_are_compared_without_case_or_trailing_punctuation():
    assert normalise_url("HTTPS://Shop.Example/east/.") == "https://shop.example/east"
    assert keys("see https://shop.example/east.") == keys("https://SHOP.example/east")
    assert keys("Mail Ann@Example.com") == {"email:ann@example.com"}
    assert not any(k.startswith("number:") for k in keys("https://shop.example/a/2026"))


def test_a_quoted_copy_of_an_address_is_not_a_second_value():
    found = extract_values('"link": "https://shop.example/east"')
    assert [item.kind.value for item in found].count("url") == 1
    assert "text:https://shop.example/east" not in {item.key for item in found}


def test_a_value_carries_the_name_it_sits_under():
    assert [item.slot for item in extract_values("rate: 4.5")] == ["rate"]
    assert [item.slot for item in extract_values("4.5", slot="rate")] == ["rate"]
    assert slot_of("/East") == "East" and slot_of("/a~1b") == "a/b" and slot_of("s1") is None


def explain(closure, text):
    (value,) = extract_values(text)
    return closure.explain(Decimal(value.amount), Decimal(value.quantum))


def test_a_number_that_follows_from_the_given_ones_is_explained_and_shows_how():
    given = extract_values("East 120 and West 80")
    closure = closure_of(given)
    assert str(explain(closure, "200")) == "200 = sum of 120, 80"
    for derived in ("40", "9600", "1.5", "100", "96", "150%", "1.2"):
        assert explain(closure, derived) is not None, derived
    assert explain(closure, "45") is None and explain(closure, "201") is None
    assert explain(closure_of(extract_values("2 and 3")), "66.7%") is not None


def test_a_count_of_the_given_items_is_explained():
    closure = closure_of(extract_values("7"), counts=[5])
    assert explain(closure, "5").operation == "count (5 items)"


def test_a_large_pool_is_cut_and_says_so():
    closure = ValueClosure([Decimal(i) + Decimal("0.5") for i in range(60)])
    assert closure.truncated


def atoms(*pairs):
    return {"out.json": [Atom(atom_id=a, text=t) for a, t in pairs]}


def test_the_rule_extractor_matches_dates_and_amounts_however_they_are_written():
    out = atoms(("/due", "2026-03-03"), ("/fee", "$1,200"))
    given = ["Due March 3, 2026. The fee is 1200 USD."]
    assert RuleExtractor(include_numbers=True).extract(REQUEST, out, given) == []


def test_a_total_the_agent_worked_out_is_not_a_finding_but_a_new_figure_is():
    out = atoms(("/total", "200"), ("/sum", "280"), ("/rate", "4.5"))
    found = RuleExtractor(include_numbers=True).extract(REQUEST, out, ["East 120", "West 80"])
    assert [item.literal for item in found] == ["4.5"]
    (item,) = found
    assert 'in "rate"' in item.statement and "sum, difference" in item.statement
    assert item.canonical == "number:4.5" and item.slot == "rate"


def test_a_second_step_uses_what_the_first_explained():
    out = atoms(("/total", "200"), ("/more", "280"))
    plain = RuleExtractor(include_numbers=True).extract(REQUEST, out, ["East 120", "West 80"])
    assert plain == []
    alone = RuleExtractor(include_numbers=True).extract(
        REQUEST, atoms(("/more", "280")), ["East 120", "West 80"]
    )
    assert [item.literal for item in alone] == ["280"]
