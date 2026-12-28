import random

import pytest

from nailong_agent_sdk.developer_tools.turning_point import TurnSearch, suspicion_of


def search(turns, spoilt, chance, draw, hints=None):
    """The turn named, how sure, and how many replays, when a sound start succeeds by ``chance``."""

    found, replays = TurnSearch(suspicion_of(turns, hints or {})), 0
    while replays < 30 and (not replays or max(found.chances().values()) < 0.9):
        after = found.next_after()
        found.saw(after, after < spoilt and draw.random() < chance)
        replays += 1
    chances = found.chances()
    named = max(chances, key=lambda turn: chances[turn])
    return named, chances[named], replays


def test_the_chances_add_up_and_a_pass_rules_out_the_turns_before_it():
    found = TurnSearch(suspicion_of(6, {}))
    assert sum(found.chances().values()) == pytest.approx(1)
    before = found.chances()
    found.saw(3, True)
    after = found.chances()
    assert sum(after.values()) == pytest.approx(1)
    assert all(after[turn] < before[turn] for turn in range(4))
    assert all(after[turn] > before[turn] for turn in range(4, 7))


@pytest.mark.parametrize("chance", [0.4, 0.8])
def test_the_turn_is_found_although_the_model_often_fails_by_itself(chance):
    draw, repeated = random.Random(3), {turn: (0, 2) for turn in range(1, 19)}
    sure = [
        (spoilt, *search(18, spoilt, chance, draw, repeated | {spoilt: (2, 2)}))
        for spoilt in range(1, 19)
        for _ in range(3)
    ]
    settled = [row for row in sure if row[2] >= 0.9]
    assert len(settled) >= 0.85 * len(sure)
    assert sum(row[0] == row[1] for row in settled) >= 0.95 * len(settled)


def test_a_wrong_hint_is_overruled_by_the_replays():
    draw = random.Random(4)
    named = [search(10, 7, 0.9, draw, {2: (2, 2), 7: (1, 2)})[0] for _ in range(20)]
    assert named.count(7) >= 18


def test_a_run_that_never_succeeds_from_the_start_blames_no_turn():
    named, chance, _ = search(5, 0, 0.0, random.Random(5))
    assert named == 0 or chance < 0.9


def test_weights_must_be_given_for_each_turn():
    with pytest.raises(ValueError, match="weight above 0"):
        TurnSearch([1.0, 0.0])
