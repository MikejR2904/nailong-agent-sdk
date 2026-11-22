import pytest

from nailong_agent_sdk.foundations.proportions import newcombe_difference, wilson_interval


def test_all_successes_leave_a_lower_bound_below_one_that_grows_with_the_trials():
    low5, high5 = wilson_interval(5, 5)
    low50, _ = wilson_interval(50, 50)
    assert high5 == pytest.approx(1.0) and 0.5 < low5 < 0.6 and low50 > 0.9


def test_no_successes_mirror_all_successes():
    low, high = wilson_interval(0, 5)
    assert low == 0.0 and high == pytest.approx(1 - wilson_interval(5, 5)[0])


def test_nothing_tried_says_nothing():
    assert wilson_interval(0, 0) == (0.0, 1.0)


@pytest.mark.parametrize(("successes", "trials"), [(-1, 3), (4, 3), (1, -1)])
def test_impossible_counts_are_refused(successes, trials):
    with pytest.raises(ValueError, match="Need 0 <= successes <= trials"):
        wilson_interval(successes, trials)


def test_five_of_five_against_none_of_five_is_clearly_positive():
    delta, low, high = newcombe_difference((5, 5), (0, 5))
    assert delta == 1.0 and low > 0.1 and high <= 1.0 + 1e-9


def test_equal_rates_have_an_interval_around_zero():
    delta, low, high = newcombe_difference((3, 10), (3, 10))
    assert delta == 0 and low < 0 < high
