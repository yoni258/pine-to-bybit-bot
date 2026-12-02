"""Tests for app.sizing: exact reference values required by the task."""

from decimal import Decimal

import pytest

from app.sizing import SizingError, calc_qty, calc_stop_price


class TestCalcQty:
    def test_btc_small_order(self):
        assert (
            calc_qty(Decimal("100"), Decimal("64250.5"), Decimal("0.001"), Decimal("0.001"))
            == Decimal("0.001")
        )

    def test_alt_order_step_one(self):
        assert (
            calc_qty(Decimal("100"), Decimal("0.5123"), Decimal("1"), Decimal("1"))
            == Decimal("195")
        )

    def test_btc_larger_order(self):
        assert (
            calc_qty(Decimal("1000"), Decimal("64250.5"), Decimal("0.001"), Decimal("0.001"))
            == Decimal("0.015")
        )

    def test_result_below_min_qty_raises(self):
        # 20 / 64250.5 -> 0.0003 -> 0 after step rounding, below min 0.001
        with pytest.raises(SizingError):
            calc_qty(Decimal("20"), Decimal("64250.5"), Decimal("0.001"), Decimal("0.001"))

    def test_zero_order_raises(self):
        with pytest.raises(SizingError):
            calc_qty(Decimal("0"), Decimal("100"), Decimal("0.001"), Decimal("0.001"))

    def test_zero_price_raises(self):
        with pytest.raises(SizingError):
            calc_qty(Decimal("100"), Decimal("0"), Decimal("0.001"), Decimal("0.001"))

    def test_result_is_exact_multiple_with_step_scale(self):
        qty = calc_qty(Decimal("1000"), Decimal("64250.5"), Decimal("0.001"), Decimal("0.001"))
        assert qty % Decimal("0.001") == 0
        # normalized to the step's number of decimals
        assert qty.as_tuple().exponent == -3

    def test_accepts_plain_ints(self):
        # int inputs are coerced, same exact result as the Decimal case
        assert calc_qty(100, 0.5123, 1, 1) == Decimal("195")


class TestCalcStopPrice:
    def test_long_rounds_down_to_tick(self):
        assert (
            calc_stop_price(Decimal("64250.5"), "long", Decimal("2"), Decimal("0.1"))
            == Decimal("62965.4")
        )

    def test_short_rounds_up_to_tick(self):
        assert (
            calc_stop_price(Decimal("64250.5"), "short", Decimal("2"), Decimal("0.1"))
            == Decimal("65535.6")
        )

    def test_long_alt(self):
        assert (
            calc_stop_price(Decimal("0.5123"), "long", Decimal("3"), Decimal("0.0001"))
            == Decimal("0.4969")
        )

    def test_short_alt(self):
        assert (
            calc_stop_price(Decimal("0.5123"), "short", Decimal("3"), Decimal("0.0001"))
            == Decimal("0.5277")
        )

    def test_pct_zero_returns_none(self):
        assert calc_stop_price(Decimal("64250.5"), "long", Decimal("0"), Decimal("0.1")) is None

    def test_negative_pct_raises(self):
        with pytest.raises(SizingError):
            calc_stop_price(Decimal("64250.5"), "long", Decimal("-1"), Decimal("0.1"))

    def test_pct_100_or_more_raises(self):
        with pytest.raises(SizingError):
            calc_stop_price(Decimal("64250.5"), "long", Decimal("100"), Decimal("0.1"))

    def test_unknown_side_raises(self):
        with pytest.raises(SizingError):
            calc_stop_price(Decimal("64250.5"), "up", Decimal("2"), Decimal("0.1"))

    def test_result_is_exact_multiple_with_tick_scale(self):
        stop = calc_stop_price(Decimal("64250.5"), "long", Decimal("2"), Decimal("0.1"))
        assert stop % Decimal("0.1") == 0
        assert stop.as_tuple().exponent == -1
