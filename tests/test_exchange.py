"""Tests for app/exchange.py. No network access: all sessions are stubs."""

from decimal import Decimal

import pytest

from app.exchange import (
    BybitExchange,
    ExchangeError,
    FakeExchange,
    Instrument,
    PaperExchange,
    Position,
)

SYMBOL = "BTCUSDT"
OTHER = "ETHUSDT"


def make_instrument():
    return Instrument(
        symbol=SYMBOL,
        qty_step=Decimal("0.001"),
        min_qty=Decimal("0.0001"),
        tick_size=Decimal("0.1"),
    )


def make_fake():
    return FakeExchange(
        instruments={SYMBOL: make_instrument()},
        prices={SYMBOL: Decimal("65000")},
    )


# ---------------------------------------------------------------------------
# FakeExchange
# ---------------------------------------------------------------------------

def test_fake_buy_then_reduce_only_sell_closes_position():
    ex = make_fake()
    o1 = ex.market_order(SYMBOL, "Buy", Decimal("0.01"))
    o2 = ex.market_order(SYMBOL, "Sell", Decimal("0.01"), reduce_only=True)
    assert (o1, o2) == ("fake-1", "fake-2")
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "none", Decimal("0"))
    assert len(ex.orders) == 2
    assert ex.orders[0] == {
        "symbol": SYMBOL, "side": "Buy", "qty": Decimal("0.01"),
        "reduce_only": False, "stop_loss": None, "order_id": "fake-1",
    }
    assert ex.orders[1]["side"] == "Sell"
    assert ex.orders[1]["reduce_only"] is True


def test_fake_sell_opens_short():
    ex = make_fake()
    ex.market_order(SYMBOL, "Sell", Decimal("0.02"))
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "short", Decimal("0.02"))


def test_fake_reduce_only_exceeding_position_raises():
    ex = make_fake()
    ex.market_order(SYMBOL, "Buy", Decimal("0.01"))
    with pytest.raises(ExchangeError):
        ex.market_order(SYMBOL, "Sell", Decimal("0.02"), reduce_only=True)
    # nothing changed by the rejected order
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "long", Decimal("0.01"))
    assert len(ex.orders) == 1


def test_fake_reduce_only_on_flat_position_raises():
    ex = make_fake()
    with pytest.raises(ExchangeError):
        ex.market_order(SYMBOL, "Buy", Decimal("0.01"), reduce_only=True)


def test_fake_unknown_symbol_raises():
    ex = make_fake()
    with pytest.raises(ExchangeError):
        ex.market_order(OTHER, "Buy", Decimal("0.01"))
    with pytest.raises(ExchangeError):
        ex.get_instrument(OTHER)


def test_fake_set_isolated_leverage_records():
    ex = make_fake()
    ex.set_isolated_leverage(SYMBOL, 10)
    assert ex.leverage == {SYMBOL: 10}


def test_fake_last_price():
    ex = make_fake()
    assert ex.get_last_price(SYMBOL) == Decimal("65000")


# ---------------------------------------------------------------------------
# Stub pybit session
# ---------------------------------------------------------------------------

class StubSession:
    """Records calls; returns canned Bybit responses or raises canned errors."""

    def __init__(self):
        self.calls: list[tuple[str, dict]] = []
        self.responses = {
            "get_instruments_info": {
                "retCode": 0, "retMsg": "OK",
                "result": {"list": [{
                    "symbol": SYMBOL,
                    "lotSizeFilter": {"qtyStep": "0.001", "minOrderQty": "0.001"},
                    "priceFilter": {"tickSize": "0.1"},
                }]},
            },
            "get_tickers": {
                "retCode": 0, "retMsg": "OK",
                "result": {"list": [{"symbol": SYMBOL, "lastPrice": "65000.5"}]},
            },
            "get_positions": {
                "retCode": 0, "retMsg": "OK",
                "result": {"list": [{"side": "Buy", "size": "0.5"}]},
            },
            "place_order": {
                "retCode": 0, "retMsg": "OK",
                "result": {"orderId": "stub-order-1"},
            },
            "switch_margin_mode": {"retCode": 0, "retMsg": "OK", "result": {}},
            "set_leverage": {"retCode": 0, "retMsg": "OK", "result": {}},
        }
        self.exceptions: dict[str, Exception] = {}

    def _dispatch(self, name: str, **kwargs):
        self.calls.append((name, kwargs))
        if name in self.exceptions:
            raise self.exceptions[name]
        return self.responses[name]

    def get_instruments_info(self, **kwargs):
        return self._dispatch("get_instruments_info", **kwargs)

    def get_tickers(self, **kwargs):
        return self._dispatch("get_tickers", **kwargs)

    def get_positions(self, **kwargs):
        return self._dispatch("get_positions", **kwargs)

    def place_order(self, **kwargs):
        return self._dispatch("place_order", **kwargs)

    def switch_margin_mode(self, **kwargs):
        return self._dispatch("switch_margin_mode", **kwargs)

    def set_leverage(self, **kwargs):
        return self._dispatch("set_leverage", **kwargs)


def make_bybit():
    session = StubSession()
    ex = BybitExchange(api_key="***", api_secret="***", testnet=True, session=session)
    return ex, session


# ---------------------------------------------------------------------------
# BybitExchange
# ---------------------------------------------------------------------------

def test_bybit_market_order_with_stop_loss():
    ex, session = make_bybit()
    order_id = ex.market_order(SYMBOL, "Buy", Decimal("0.015"),
                               reduce_only=False, stop_loss=Decimal("62965.4"))
    assert order_id == "stub-order-1"
    name, kwargs = session.calls[-1]
    assert name == "place_order"
    assert kwargs == {
        "category": "linear",
        "symbol": SYMBOL,
        "side": "Buy",
        "orderType": "Market",
        "qty": "0.015",
        "reduceOnly": False,
        "positionIdx": 0,
        "stopLoss": "62965.4",
    }


def test_bybit_market_order_without_stop_loss_has_no_key():
    ex, session = make_bybit()
    ex.market_order(SYMBOL, "Sell", Decimal("0.01"))
    name, kwargs = session.calls[-1]
    assert name == "place_order"
    assert "stopLoss" not in kwargs
    assert kwargs["reduceOnly"] is False


def test_bybit_get_position_short():
    ex, session = make_bybit()
    session.responses["get_positions"] = {
        "retCode": 0, "retMsg": "OK",
        "result": {"list": [{"side": "Sell", "size": "0.5"}]},
    }
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "short", Decimal("0.5"))


def test_bybit_get_position_empty_side_is_none():
    ex, session = make_bybit()
    session.responses["get_positions"] = {
        "retCode": 0, "retMsg": "OK",
        "result": {"list": [{"side": "", "size": "0"}]},
    }
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "none", Decimal("0"))


def test_bybit_set_leverage_ignores_already_set_from_switch_margin_mode():
    ex, session = make_bybit()
    session.exceptions["switch_margin_mode"] = Exception(
        "ErrCode: 110026, switch margin mode failed: already set"
    )
    ex.set_isolated_leverage(SYMBOL, 10)  # must not raise
    names = [name for name, _ in session.calls]
    assert "set_leverage" in names
    lev_kwargs = [kw for name, kw in session.calls if name == "set_leverage"][0]
    assert lev_kwargs["buyLeverage"] == "10"
    assert lev_kwargs["sellLeverage"] == "10"


def test_bybit_set_leverage_ignores_110043_from_set_leverage():
    ex, session = make_bybit()
    session.exceptions["set_leverage"] = Exception(
        "ErrCode: 110043, leverage not modified"
    )
    ex.set_isolated_leverage(SYMBOL, 5)  # must not raise


def test_bybit_set_leverage_other_error_raises_exchange_error():
    ex, session = make_bybit()
    session.exceptions["switch_margin_mode"] = Exception("ErrCode: 10006, invalid symbol")
    with pytest.raises(ExchangeError, match="invalid symbol"):
        ex.set_isolated_leverage(SYMBOL, 5)


def test_bybit_ret_code_nonzero_raises():
    ex, session = make_bybit()
    session.responses["place_order"] = {
        "retCode": 10001, "retMsg": "Invalid API key", "result": {},
    }
    with pytest.raises(ExchangeError, match="Invalid API key"):
        ex.market_order(SYMBOL, "Buy", Decimal("0.01"))


def test_bybit_instrument_and_last_price_from_stub():
    ex, session = make_bybit()
    inst = ex.get_instrument(SYMBOL)
    assert inst == Instrument(SYMBOL, Decimal("0.001"), Decimal("0.001"), Decimal("0.1"))
    assert ex.get_last_price(SYMBOL) == Decimal("65000.5")
    # instrument is cached
    ex.get_instrument(SYMBOL)
    info_calls = [name for name, _ in session.calls if name == "get_instruments_info"]
    assert len(info_calls) == 1


# ---------------------------------------------------------------------------
# PaperExchange
# ---------------------------------------------------------------------------

def test_paper_get_instrument_parses_strings_and_caches():
    session = StubSession()
    ex = PaperExchange(session=session)
    inst = ex.get_instrument(SYMBOL)
    assert inst == Instrument(SYMBOL, Decimal("0.001"), Decimal("0.001"), Decimal("0.1"))
    assert ex.get_instrument(SYMBOL) is inst
    info_calls = [name for name, _ in session.calls if name == "get_instruments_info"]
    assert info_calls == ["get_instruments_info"]  # exactly one hit on the session


def test_paper_last_price():
    ex = PaperExchange(session=StubSession())
    assert ex.get_last_price(SYMBOL) == Decimal("65000.5")


def test_paper_positions_and_order_ids():
    ex = PaperExchange(session=StubSession())
    o1 = ex.market_order(SYMBOL, "Buy", Decimal("0.001"))
    o2 = ex.market_order(SYMBOL, "Sell", Decimal("0.001"), reduce_only=True)
    assert (o1, o2) == ("paper-1", "paper-2")
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "none", Decimal("0"))


def test_paper_reduce_only_flip_raises():
    ex = PaperExchange(session=StubSession())
    ex.market_order(SYMBOL, "Buy", Decimal("0.002"))
    with pytest.raises(ExchangeError):
        ex.market_order(SYMBOL, "Sell", Decimal("0.003"), reduce_only=True)
