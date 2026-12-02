"""Webhook payload model (the TradingView alert JSON body).

Pydantic v2. ``symbol`` is normalized (strip + upper); ``order_usdt`` and
``stop_loss_pct`` are optional Decimal ranges.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, field_validator


class Signal(BaseModel):
    passphrase: str
    symbol: str
    action: Literal["buy", "sell", "close"]
    order_usdt: Decimal | None = None
    stop_loss_pct: Decimal | None = None
    id: str | None = None

    @field_validator("symbol")
    @classmethod
    def _normalize_symbol(cls, value: str) -> str:
        symbol = value.strip().upper()
        # TradingView names Bybit perpetuals "BTCUSDT.P"; the API wants "BTCUSDT".
        if symbol.endswith(".P"):
            symbol = symbol[:-2]
        return symbol

    @field_validator("order_usdt")
    @classmethod
    def _check_order_usdt(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and value <= 0:
            raise ValueError("order_usdt must be > 0")
        return value

    @field_validator("stop_loss_pct")
    @classmethod
    def _check_stop_loss_pct(cls, value: Decimal | None) -> Decimal | None:
        if value is not None and not (0 <= value < 100):
            raise ValueError("stop_loss_pct must be in [0, 100)")
        return value
