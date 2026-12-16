import random

import pytest

from nailong_agent_sdk.foundations.agreement import (
    accept_threshold,
    alpha_interval,
    brier_score,
    cohen_kappa,
    dawid_skene,
    error_correlation,
    expected_calibration_error,
    gwet_ac1,
    krippendorff_alpha,
    mean_pairwise,
    modal_share,
    reliability_bins,
)


def test_alpha_matches_the_value_worked_by_hand():
    units = [["a", "a"], ["a", "b"], ["b", "b"], ["b", "b"]]
    assert krippendorff_alpha(units) == pytest.approx(1 - 0.25 / (30 / 56))


def test_alpha_is_one_for_perfect_agreement_and_undefined_without_variation():
    assert krippendorff_alpha([["a", "a"], ["b", "b"]]) == pytest.approx(1.0)
    assert krippendorff_alpha([["a", "a"], ["a", "a"]]) is None
    assert krippendorff_alpha([]) is None


def test_alpha_ignores_missing_ratings_and_units_with_a_single_rating():
    full = [["a", "a", "b"], ["b", "b", "b"], ["a", "b", "b"]]
    gappy = [*full, ["a", None, None], [None, None, None]]
    assert krippendorff_alpha(gappy) == pytest.approx(krippendorff_alpha(full))


def test_alpha_is_below_zero_when_raters_disagree_more_than_chance():
    assert krippendorff_alpha([["a", "b"], ["b", "a"], ["a", "b"], ["b", "a"]]) < 0


def test_the_interval_is_repeatable_holds_the_estimate_and_widens_with_less_data():
    generator = random.Random(3)
    units = [
        [label, label if generator.random() < 0.9 else ("b" if label == "a" else "a")]
        for label in (generator.choice("ab") for _ in range(120))
    ]
    low, high = alpha_interval(units, seed=7)
    assert alpha_interval(units, seed=7) == (low, high)
    assert low <= krippendorff_alpha(units) <= high
    small_low, small_high = alpha_interval(units[:20], seed=7)
    assert small_high - small_low > high - low


def test_the_interval_refuses_bad_parameters_and_an_empty_set():
    with pytest.raises(ValueError, match="resamples"):
        alpha_interval([["a", "b"]], resamples=0)
    assert alpha_interval([]) is None


def test_kappa_and_ac1_match_hand_values_and_refuse_unequal_lengths():
    first, second = ["a", "a", "b", "b"], ["a", "b", "b", "b"]
    assert cohen_kappa(first, second) == pytest.approx(0.5)
    assert gwet_ac1(first, second) == pytest.approx((0.75 - 0.46875) / (1 - 0.46875))
    with pytest.raises(ValueError, match="same number"):
        cohen_kappa(["a"], ["a", "b"])
    assert cohen_kappa(["a", "a"], ["a", "a"]) is None
    assert gwet_ac1(["a", "a"], ["a", "a"]) is None


def test_with_one_label_far_commoner_kappa_collapses_while_ac1_and_the_share_say_why():
    first = ["p"] * 94 + ["f"] * 3 + ["p"] * 3
    second = ["p"] * 94 + ["p"] * 3 + ["f"] * 3
    assert cohen_kappa(first, second) < 0.0
    assert gwet_ac1(first, second) > 0.9
    assert modal_share(first + second) == pytest.approx(0.97)
    assert modal_share([]) is None


def test_the_mean_over_pairs_uses_only_items_both_rated():
    ratings = {
        "x": ["a", "a", "b", None],
        "y": ["a", "b", "b", "a"],
        "z": ["a", "a", "b", "a"],
    }
    assert mean_pairwise(ratings, "kappa") is not None
    assert mean_pairwise({"x": ["a"]}, "ac1") is None
    with pytest.raises(ValueError, match="kappa"):
        mean_pairwise(ratings, "other")


def noisy_panel(seed, items=300, accuracies=(0.9, 0.8, 0.7)):
    generator = random.Random(seed)
    truth, votes = {}, {}
    for index in range(items):
        label = "pass" if generator.random() < 0.6 else "fail"
        truth[f"i{index}"] = label
        votes[f"i{index}"] = {}
        for rater, accuracy in zip("abc", accuracies, strict=True):
            right = generator.random() < accuracy
            other = "fail" if label == "pass" else "pass"
            votes[f"i{index}"][rater] = label if right else other
    return truth, votes


def test_dawid_skene_recovers_each_raters_accuracy_without_any_gold_label():
    truth, votes = noisy_panel(1)
    fitted = dawid_skene(votes, ("pass", "fail"), iterations=500, tolerance=1e-4)
    assert fitted.converged
    for rater, accuracy in zip("abc", (0.9, 0.8, 0.7), strict=True):
        diagonal = fitted.confusion[rater]["pass"]["pass"], fitted.confusion[rater]["fail"]["fail"]
        assert all(abs(value - accuracy) < 0.1 for value in diagonal)
    right = sum(
        max(fitted.posteriors[item], key=fitted.posteriors[item].get) == truth[item]
        for item in truth
    )
    assert right / len(truth) > 0.85
    assert fitted.priors["pass"] == pytest.approx(0.6, abs=0.1)


def test_anchors_fix_the_classes_and_a_panel_worse_than_chance_is_resolved():
    truth, votes = noisy_panel(2, accuracies=(0.2, 0.25, 0.3))
    anchors = {item: truth[item] for item in list(truth)[:60]}
    fitted = dawid_skene(votes, ("pass", "fail"), anchors=anchors)
    assert fitted.anchored == frozenset(anchors)
    assert fitted.confusion["a"]["pass"]["pass"] < 0.5
    assert all(fitted.posteriors[item][anchors[item]] == 1.0 for item in anchors)


def test_dawid_skene_refuses_bad_inputs():
    with pytest.raises(ValueError, match="two classes"):
        dawid_skene({"i": {"a": "x"}}, ("x",))
    with pytest.raises(ValueError, match="outside the classes"):
        dawid_skene({"i": {"a": "x"}}, ("x", "y"), anchors={"i": "z"})
    with pytest.raises(ValueError, match="iterations"):
        dawid_skene({"i": {"a": "x"}}, ("x", "y"), iterations=0)


def test_error_correlation_separates_raters_that_fail_together():
    together = [True, False, True, False, False, True, False, False]
    assert error_correlation(together, together) == pytest.approx(1.0)
    apart = [not item for item in together]
    assert error_correlation(together, apart) == pytest.approx(-1.0)
    assert error_correlation([False] * 4, [True, False, True, False]) is None


def test_brier_ece_and_the_reliability_bins_describe_miscalibration():
    scores = [0.9] * 10 + [0.1] * 10
    perfect = [True] * 9 + [False] + [False] * 9 + [True]
    assert brier_score(scores, perfect) == pytest.approx(0.09)
    assert expected_calibration_error(scores, perfect) == pytest.approx(0.0)
    overconfident = [True] * 5 + [False] * 5 + [False] * 10
    assert expected_calibration_error(scores, overconfident) == pytest.approx(0.25)
    bins = reliability_bins(scores, overconfident, bins=2)
    assert [item.count for item in bins] == [10, 10] and bins[1].rate == 0.5
    assert brier_score([], []) is None and expected_calibration_error([], []) is None
    with pytest.raises(ValueError, match="probabilities"):
        brier_score([1.5], [True])


def test_the_accept_threshold_is_the_lowest_score_that_keeps_false_accepts_bounded():
    scores = [0.95] * 40 + [0.6] * 40 + [0.3] * 40
    truth = [True] * 40 + [True] * 30 + [False] * 10 + [False] * 40
    assert accept_threshold(scores, truth, max_false_accept=0.1) == 0.95
    assert accept_threshold(scores, truth, max_false_accept=0.3) == 0.6
    assert accept_threshold([0.4] * 5, [False] * 5, max_false_accept=0.1) is None
    with pytest.raises(ValueError, match="max_false_accept"):
        accept_threshold(scores, truth, max_false_accept=1.5)
