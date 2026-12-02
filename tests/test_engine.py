"""Tests for app/engine.py: the reference scenario from task3.md.

Every check uses the exact Decimal values required by the task and a hand
advanced fake clock (default +10s between steps unless a check says otherwise).
No network access: the exchange is a FakeExchange.
"""

from decimal import Decimal

from app.config import Settings
from app.engine import Engine
from app.exchange import FakeExchange, Instrument, Position
from app.models import Signal

SYMBOL = "BTCUSDT"
PRICE = Decimal("64250.5")


class FakeClock:
    """Monotonic-style clock advanced by hand."""

    def __init__(self, start: float = 0.0):
        self.now = float(start)

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += float(seconds)


def make_exchange() -> FakeExchange:
    """BTCUSDT: qty_step 0.001, min_qty 0.001, tick 0.1, price 64250.5."""
    return FakeExchange(
        instruments={
            SYMBOL: Instrument(
                symbol=SYMBOL,
                qty_step=Decimal("0.001"),
                min_qty=Decimal("0.001"),
                tick_size=Decimal("0.1"),
            )
        },
        prices={SYMBOL: PRICE},
    )


def make_settings(**overrides) -> Settings:
    base = dict(
        passphrase="x",
        dry_run=True,
        testnet=True,
        default_order_usdt=Decimal("1000"),
        default_stop_loss_pct=Decimal("2"),
        leverage=3,
        dedupe_seconds=5,
    )
    base.update(overrides)
    return Settings(**base)


def make_engine(settings: Settings | None = None,
                notifier=None,
                exchange: FakeExchange | None = None,
                clock: FakeClock | None = None):
    exchange = exchange if exchange is not None else make_exchange()
    settings = settings if settings is not None else make_settings()
    clock = clock if clock is not None else FakeClock()
    engine = Engine(exchange, settings, notifier=notifier, clock=clock)
    return engine, exchange, clock


def sig(action: str, **kw) -> Signal:
    data = {"passphrase": "x", "symbol": SYMBOL, "action": action}
    data.update(kw)
    return Signal(**data)


def test_reference_scenario_checks_1_to_8():
    engine, ex, clock = make_engine()

    # 1. buy -> "opened"; order Buy qty 0.015 stop 62965.4; leverage 3
    r = engine.handle(sig("buy"))
    assert r.status == "opened"
    assert ex.orders[-1] == {
        "symbol": SYMBOL, "side": "Buy", "qty": Decimal("0.015"),
        "reduce_only": False, "stop_loss": Decimal("62965.4"),
        "order_id": "fake-1",
    }
    assert ex.leverage[SYMBOL] == 3
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "long", Decimal("0.015"))

    # 2. buy again -> "ignored" (already long)
    clock.advance(10)
    assert engine.handle(sig("buy")).status == "ignored"
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "long", Decimal("0.015"))

    # 3. sell -> "flipped"; two new orders then short 0.015
    clock.advance(10)
    before = len(ex.orders)
    r = engine.handle(sig("sell"))
    assert r.status == "flipped"
    assert len(ex.orders) == before + 2
    assert ex.orders[-2] == {
        "symbol": SYMBOL, "side": "Sell", "qty": Decimal("0.015"),
        "reduce_only": True, "stop_loss": None, "order_id": "fake-2",
    }
    assert ex.orders[-1] == {
        "symbol": SYMBOL, "side": "Sell", "qty": Decimal("0.015"),
        "reduce_only": False, "stop_loss": Decimal("65535.6"),
        "order_id": "fake-3",
    }
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "short", Decimal("0.015"))

    # 4. close -> "closed"; order Buy 0.015 reduce_only True; position none
    clock.advance(10)
    before = len(ex.orders)
    r = engine.handle(sig("close"))
    assert r.status == "closed"
    assert len(ex.orders) == before + 1
    assert ex.orders[-1] == {
        "symbol": SYMBOL, "side": "Buy", "qty": Decimal("0.015"),
        "reduce_only": True, "stop_loss": None, "order_id": "fake-4",
    }
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "none", Decimal("0"))

    # 5. close -> "ignored"
    clock.advance(10)
    assert engine.handle(sig("close")).status == "ignored"

    # 6. buy with order_usdt 20 -> "rejected", no new order
    clock.advance(10)
    before = len(ex.orders)
    assert engine.handle(sig("buy", order_usdt=Decimal("20"))).status == "rejected"
    assert len(ex.orders) == before

    # 7. two buys with the same id "abc" (a close in between) -> 2nd "ignored"
    clock.advance(10)
    assert engine.handle(sig("buy", id="abc")).status == "opened"
    clock.advance(10)
    assert engine.handle(sig("close")).status == "closed"
    clock.advance(10)
    assert engine.handle(sig("buy", id="abc")).status == "ignored"

    # 8. dedupe is per symbol + action: a repeated sell 2s later is ignored,
    #    but a close 2s after a sell goes through.
    clock.advance(10)
    before = len(ex.orders)
    assert engine.handle(sig("sell")).status == "opened"  # flat after check 7
    clock.advance(2)
    r = engine.handle(sig("sell"))
    assert r.status == "ignored" and "duplicate" in r.message
    assert len(ex.orders) == before + 1
    clock.advance(2)
    assert engine.handle(sig("close")).status == "closed"
    assert ex.get_position(SYMBOL).side == "none"


def test_flip_that_fails_sizing_keeps_the_old_position():
    engine, ex, clock = make_engine()
    assert engine.handle(sig("buy")).status == "opened"
    clock.advance(10)
    r = engine.handle(sig("sell", order_usdt=Decimal("20")))  # 20 USDT < min lot
    assert r.status == "rejected"
    assert len(ex.orders) == 1  # nothing was closed
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "long", Decimal("0.015"))


def test_check_9_allowed_symbols_rejects():
    settings = make_settings(allowed_symbols=frozenset({"ETHUSDT"}))
    engine, ex, clock = make_engine(settings=settings)
    r = engine.handle(sig("buy"))  # symbol is BTCUSDT, not in the allow-list
    assert r.status == "rejected"
    assert ex.orders == []


class RaisingNotifier:
    """Notifier that always raises -- handle() must survive it."""

    def send(self, text: str) -> None:
        raise RuntimeError("notifier exploded")


def test_check_10_notifier_error_does_not_break_handle():
    engine, ex, clock = make_engine(notifier=RaisingNotifier())
    r = engine.handle(sig("buy"))
    assert r.status == "opened"
    assert ex.get_position(SYMBOL) == Position(SYMBOL, "long", Decimal("0.015"))
