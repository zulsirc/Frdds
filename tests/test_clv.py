import math

from football_edge_lite.normalize.clv import clv_ratio
from football_edge_lite.utils.odds import devig_proportional, fair_price, implied_prob


def test_implied_prob_basic():
    assert abs(implied_prob(2.0) - 0.5) < 1e-12
    assert abs(implied_prob(4.0) - 0.25) < 1e-12


def test_devig_sums_to_one():
    fair = devig_proportional({"home": 2.0, "away": 2.0})
    assert abs(sum(fair.values()) - 1.0) < 1e-12
    assert abs(fair["home"] - 0.5) < 1e-12


def test_devig_three_way_with_margin():
    # 1.9/3.5/4.0 → overround > 1
    prices = {"home": 1.9, "draw": 3.5, "away": 4.0}
    fair = devig_proportional(prices)
    assert abs(sum(fair.values()) - 1.0) < 1e-9
    for p in fair.values():
        assert 0 < p < 1


def test_clv_ratio_positive_when_taken_better_than_close():
    fair_close_p = 0.5  # fair close decimal odds = 2.0
    # Taken 2.10, close 2.00 → CLV = 5%
    assert abs(clv_ratio(2.10, fair_close_p) - 0.05) < 1e-9


def test_clv_ratio_negative_when_taken_worse():
    fair_close_p = 0.5
    assert clv_ratio(1.90, fair_close_p) < 0


def test_clv_ratio_nan_for_missing_close():
    assert math.isnan(clv_ratio(2.0, None))
    assert math.isnan(clv_ratio(2.0, float("nan")))
