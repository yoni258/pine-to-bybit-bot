"""Exchange abstractions for the Bybit USDT perpetual bot.

Types (Instrument, Position), the ExchangeClient protocol, and three
implementations:

- FakeExchange: fully in-memory, used by tests and as the base of PaperExchange.
- PaperExchange: real public Bybit market data (no keys), positions in memory.
- BybitExchange: authenticated V5 API client (testnet by default).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol


@dataclass(frozen=True)
class Instrument:
    symbol: str
    qty_step: Decimal
    min_qty: Decimal
    tick_size: Decimal


@dataclass(frozen=True)
class Position:
    symbol: str
    side: str      # "long", "short" or "none"
    size: Decimal  # always >= 0


class ExchangeError(RuntimeError):
    """Any exchange-level failure: API errors, unknown symbols, bad requests."""


class ExchangeClient(Protocol):
    def get_instrument(self, symbol: str) -> Instrument: ...

    def get_last_price(self, symbol: str) -> Decimal: ...

    def get_position(self, symbol: str) -> Position: ...

    def set_isolated_leverage(self, symbol: str, leverage: int) -> None: ...

    def market_order(self, symbol: str, side: str, qty: Decimal,
                     reduce_only: bool = False,
                     stop_loss: Decimal | None = None) -> str:
        """Place a market order. side is "Buy" or "Sell"; returns order id."""
        ...


# ---------------------------------------------------------------------------
# Shared helpers (used by the public-data implementations)
# ---------------------------------------------------------------------------

def _check_response(resp: dict) -> dict:
    """Raise ExchangeError when Bybit reports a non-zero retCode."""
    if resp["retCode"] != 0:
        raise ExchangeError(resp.get("retMsg", "unknown Bybit error"))
    return resp


def _parse_instrument(symbol: str, data: dict) -> Instrument:
    return Instrument(
        symbol=symbol,
        qty_step=Decimal(data["lotSizeFilter"]["qtyStep"]),
        min_qty=Decimal(data["lotSizeFilter"]["minOrderQty"]),
        tick_size=Decimal(data["priceFilter"]["tickSize"]),
    )


def _fetch_instrument(session, cache: dict[str, Instrument], symbol: str) -> Instrument:
    if symbol in cache:
        return cache[symbol]
    resp = _check_response(session.get_instruments_info(category="linear", symbol=symbol))
    instrument = _parse_instrument(symbol, resp["result"]["list"][0])
    cache[symbol] = instrument
    return instrument


def _fetch_last_price(session, symbol: str) -> Decimal:
    resp = _check_response(session.get_tickers(category="linear", symbol=symbol))
    return Decimal(resp["result"]["list"][0]["lastPrice"])


# ---------------------------------------------------------------------------
# FakeExchange
# ---------------------------------------------------------------------------

class FakeExchange:
    """In-memory exchange: fixed instruments/prices, net position accounting.

    Buy adds to the (signed) position, Sell subtracts. A reduce_only order
    that would open, flip or exceed the current position raises ExchangeError.
    """

    def __init__(self, instruments: dict[str, Instrument], prices: dict[str, Decimal]):
        self._instruments = dict(instruments)
        self._prices = dict(prices)
        self.orders: list[dict] = []
        self.leverage: dict[str, int] = {}
        self._net: dict[str, Decimal] = {}
        self._order_counter = 0
        self._id_prefix = "fake"
        self._session = None
        self._instrument_cache: dict[str, Instrument] = {}

    def get_instrument(self, symbol: str) -> Instrument:
        if symbol not in self._instruments:
            raise ExchangeError(f"unknown symbol: {symbol}")
        return self._instruments[symbol]

    def get_last_price(self, symbol: str) -> Decimal:
        if symbol not in self._prices:
            raise ExchangeError(f"unknown symbol: {symbol}")
        return self._prices[symbol]

    def get_position(self, symbol: str) -> Position:
        self.get_instrument(symbol)
        net = self._net.get(symbol, Decimal(0))
        if net > 0:
            side = "long"
        elif net < 0:
            side = "short"
        else:
            side = "none"
        return Position(symbol, side, abs(net))

    def set_isolated_leverage(self, symbol: str, leverage: int) -> None:
        self.get_instrument(symbol)
        self.leverage[symbol] = int(leverage)

    def market_order(self, symbol: str, side: str, qty: Decimal,
                     reduce_only: bool = False,
                     stop_loss: Decimal | None = None) -> str:
        self.get_instrument(symbol)
        if side not in ("Buy", "Sell"):
            raise ExchangeError(f"invalid side: {side!r}")
        if qty < 0:
            raise ExchangeError("qty must be >= 0")
        net = self._net.get(symbol, Decimal(0))
        new_net = net + (qty if side == "Buy" else -qty)
        if reduce_only and (
            net == 0
            or abs(new_net) > abs(net)
            or (new_net != 0 and (net > 0) != (new_net > 0))
        ):
            raise ExchangeError("reduce_only order would open or flip the position")
        self._net[symbol] = new_net
        self._order_counter += 1
        order_id = f"{self._id_prefix}-{self._order_counter}"
        self.orders.append({
            "symbol": symbol,
            "side": side,
            "qty": qty,
            "reduce_only": reduce_only,
            "stop_loss": stop_loss,
            "order_id": order_id,
        })
        return order_id


# ---------------------------------------------------------------------------
# PaperExchange
# ---------------------------------------------------------------------------

class PaperExchange(FakeExchange):
    """Real public Bybit market data, no API keys; positions kept in memory."""

    def __init__(self, session=None):
        super().__init__(instruments={}, prices={})
        if session is None:
            from pybit.unified_trading import HTTP
            session = HTTP(testnet=False)
        self._session = session
        self._id_prefix = "paper"

    def get_instrument(self, symbol: str) -> Instrument:
        return _fetch_instrument(self._session, self._instrument_cache, symbol)

    def get_last_price(self, symbol: str) -> Decimal:
        return _fetch_last_price(self._session, symbol)


# ---------------------------------------------------------------------------
# BybitExchange
# ---------------------------------------------------------------------------

class BybitExchange:
    """Authenticated Bybit V5 client (testnet by default)."""

    def __init__(self, api_key: str, api_secret: str, testnet: bool = True, session=None):
        if session is None:
            from pybit.unified_trading import HTTP
            session = HTTP(testnet=testnet, api_key=api_key, api_secret=api_secret)
        self._session = session
        self._instrument_cache: dict[str, Instrument] = {}

    def get_instrument(self, symbol: str) -> Instrument:
        return _fetch_instrument(self._session, self._instrument_cache, symbol)

    def get_last_price(self, symbol: str) -> Decimal:
        return _fetch_last_price(self._session, symbol)

    def get_position(self, symbol: str) -> Position:
        resp = _check_response(self._session.get_positions(category="linear", symbol=symbol))
        data = resp["result"]["list"][0]
        side = {"Buy": "long", "Sell": "short"}.get(data["side"], "none")
        return Position(symbol, side, Decimal(data["size"]))

    def set_isolated_leverage(self, symbol: str, leverage: int) -> None:
        lev = str(int(leverage))
        calls = (
            lambda: self._session.switch_margin_mode(
                category="linear", symbol=symbol, tradeMode=1,
                buyLeverage=lev, sellLeverage=lev,
            ),
            lambda: self._session.set_leverage(
                category="linear", symbol=symbol,
                buyLeverage=lev, sellLeverage=lev,
            ),
        )
        for call in calls:
            try:
                _check_response(call())
            except Exception as exc:
                # 110026/110043: mode or leverage already set as requested -> ignore.
                if "110026" not in str(exc) and "110043" not in str(exc):
                    raise ExchangeError(f"failed to set isolated leverage: {exc}") from exc

    def market_order(self, symbol: str, side: str, qty: Decimal,
                     reduce_only: bool = False,
                     stop_loss: Decimal | None = None) -> str:
        kwargs = {
            "category": "linear",
            "symbol": symbol,
            "side": side,
            "orderType": "Market",
            "qty": str(qty),
            "reduceOnly": reduce_only,
            "positionIdx": 0,
        }
        if stop_loss is not None:
            kwargs["stopLoss"] = str(stop_loss)
        resp = _check_response(self._session.place_order(**kwargs))
        return resp["result"]["orderId"]
