"""Trading engine: turn a Signal into exchange actions and a Result.

``handle`` is serialized with a lock and throttles duplicate alerts:
- the same ``id`` is ignored for 600 s;
- the same symbol + action is ignored within ``settings.dedupe_seconds``
  (TradingView sometimes fires one alert twice). A different action on the
  same symbol - for example a close right after a buy - always goes through.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from app.exchange import ExchangeError
from app.models import Signal
from app.sizing import SizingError, calc_qty, calc_stop_price

if TYPE_CHECKING:  # pragma: no cover - typing only
    from app.config import Settings

# How long a signal ``id`` stays "seen" for the id-dedupe check.
_ID_SEEN_WINDOW_S = 600.0


@dataclass
class Result:
    status: str  # "opened"|"flipped"|"closed"|"ignored"|"rejected"|"error"
    message: str
    order_ids: list[str] = field(default_factory=list)


class Engine:
    def __init__(self, exchange, settings, notifier=None, clock=time.monotonic):
        self._exchange = exchange
        self._settings: Settings = settings
        self._notifier = notifier
        self._clock = clock
        self._lock = threading.Lock()
        self._seen_ids: dict[str, float] = {}
        self._last_seen: dict[tuple[str, str], float] = {}

    def handle(self, signal: Signal) -> Result:
        with self._lock:
            result = self._handle(signal)
        self._report(signal, result)
        return result

    # -- internals (caller holds the lock) ----------------------------------

    def _handle(self, signal: Signal) -> Result:
        symbol = signal.symbol
        now = self._clock()

        # 1. symbol allow-list (if configured)
        allowed = self._settings.allowed_symbols
        if allowed and symbol not in allowed:
            return Result("rejected", f"symbol {symbol} is not in ALLOWED_SYMBOLS")

        # 2. duplicate / throttle checks
        if signal.id is not None:
            seen = self._seen_ids.get(signal.id)
            if seen is not None and (now - seen) <= _ID_SEEN_WINDOW_S:
                return Result("ignored", f"duplicate signal id {signal.id!r} (within 600s)")

        key = (symbol, signal.action)
        last = self._last_seen.get(key)
        if last is not None and (now - last) <= self._settings.dedupe_seconds:
            return Result(
                "ignored",
                f"duplicate: {symbol} {signal.action} seen {now - last:.1f}s ago "
                f"(<= {self._settings.dedupe_seconds:.1f}s)",
            )

        # Passed the checks -> remember them now (before any action).
        if signal.id is not None:
            self._seen_ids[signal.id] = now
        self._last_seen[key] = now

        # 3/4. act (sizing/exchange failures map to a Result, never an exception)
        try:
            if signal.action == "close":
                return self._close(symbol)
            return self._open(symbol, signal.action, signal.order_usdt, signal.stop_loss_pct)
        except SizingError as exc:
            return Result("rejected", f"{symbol}: {exc}")
        except ExchangeError as exc:
            return Result("error", f"{symbol}: {exc}")

    def _close(self, symbol: str) -> Result:
        pos = self._exchange.get_position(symbol)
        if pos.side == "none":
            return Result("ignored", f"no {symbol} position to close")
        opposite = "Sell" if pos.side == "long" else "Buy"
        order_id = self._exchange.market_order(symbol, opposite, pos.size, reduce_only=True)
        return Result("closed", f"closed {symbol} (was {pos.side} {pos.size})", [order_id])

    def _open(self, symbol: str, action: str, order_usdt, stop_loss_pct) -> Result:
        settings = self._settings
        target_side = "long" if action == "buy" else "short"
        order_side = "Buy" if action == "buy" else "Sell"

        pos = self._exchange.get_position(symbol)
        if pos.side == target_side:
            return Result("ignored", f"already {target_side} on {symbol}")

        # Size everything BEFORE touching the exchange: if sizing fails on a
        # flip, the old position must stay open instead of being closed with
        # nothing opened in its place.
        instrument = self._exchange.get_instrument(symbol)
        price = self._exchange.get_last_price(symbol)
        notional = order_usdt if order_usdt is not None else settings.default_order_usdt
        qty = calc_qty(notional, price, instrument.qty_step, instrument.min_qty)
        pct = stop_loss_pct if stop_loss_pct is not None else settings.default_stop_loss_pct
        stop = calc_stop_price(price, target_side, pct, instrument.tick_size)

        flipped = pos.side != "none"
        order_ids: list[str] = []
        if flipped:
            close_side = "Sell" if pos.side == "long" else "Buy"
            order_ids.append(
                self._exchange.market_order(symbol, close_side, pos.size, reduce_only=True)
            )

        self._exchange.set_isolated_leverage(symbol, settings.leverage)
        order_ids.append(self._exchange.market_order(symbol, order_side, qty, stop_loss=stop))

        if flipped:
            message = f"flipped {symbol} {pos.side} -> {target_side} (qty {qty}, stop {stop})"
            return Result("flipped", message, order_ids)
        message = f"opened {target_side} {symbol} (qty {qty}, stop {stop})"
        return Result("opened", message, order_ids)

    # -- reporting ----------------------------------------------------------

    def _report(self, signal: Signal, result: Result) -> None:
        logging.info(
            "%s %s (id=%s) -> %s: %s",
            signal.symbol,
            signal.action,
            signal.id if signal.id is not None else "-",
            result.status,
            result.message,
        )
        if self._notifier is None:
            return
        text = f"{signal.symbol} {signal.action}: {result.status} - {result.message}"
        try:
            self._notifier.send(text)
        except Exception as exc:  # noqa: BLE001 - notifier must never break trading
            logging.warning("notifier.send failed: %s", exc)
