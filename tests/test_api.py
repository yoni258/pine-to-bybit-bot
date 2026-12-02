"""Tests for app/main.py (the FastAPI app) against the task's 4 API checks.

Uses a FakeExchange (no network) and NullNotifier. The four checks:
1. wrong passphrase -> 401
2. action "hold"   -> 422
3. correct buy     -> 200 and status "opened"
4. GET /health     -> {"status": "ok", "dry_run": true, "testnet": true}
"""

from decimal import Decimal

from fastapi.testclient import TestClient

from app.config import Settings
from app.exchange import FakeExchange, Instrument
from app.main import create_app
from app.notify import NullNotifier

SYMBOL = "BTCUSDT"
PASSPHRASE = "secret"


def make_client() -> TestClient:
    exchange = FakeExchange(
        instruments={
            SYMBOL: Instrument(
                symbol=SYMBOL,
                qty_step=Decimal("0.001"),
                min_qty=Decimal("0.001"),
                tick_size=Decimal("0.1"),
            )
        },
        prices={SYMBOL: Decimal("64250.5")},
    )
    settings = Settings(
        passphrase=PASSPHRASE,
        dry_run=True,
        testnet=True,
        default_order_usdt=Decimal("1000"),
        default_stop_loss_pct=Decimal("2"),
        leverage=3,
    )
    app = create_app(settings=settings, exchange=exchange, notifier=NullNotifier())
    return TestClient(app)


def test_wrong_passphrase_401():
    client = make_client()
    resp = client.post(
        "/webhook",
        json={"passphrase": "wrong", "symbol": SYMBOL, "action": "buy"},
    )
    assert resp.status_code == 401
    assert resp.json() == {"detail": "bad passphrase"}


def test_bad_action_422():
    client = make_client()
    resp = client.post(
        "/webhook",
        json={"passphrase": PASSPHRASE, "symbol": SYMBOL, "action": "hold"},
    )
    assert resp.status_code == 422


def test_correct_buy_200_opened():
    client = make_client()
    resp = client.post(
        "/webhook",
        json={"passphrase": PASSPHRASE, "symbol": SYMBOL, "action": "buy"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["status"] == "opened"
    assert "message" in body
    assert body["order_ids"]


def test_health():
    client = make_client()
    resp = client.get("/health")
    assert resp.status_code == 200
    assert resp.json() == {"status": "ok", "dry_run": True, "testnet": True}


def test_tradingview_perpetual_suffix_is_stripped():
    from app.models import Signal
    assert Signal(passphrase="x", symbol=" btcusdt.p ", action="buy").symbol == "BTCUSDT"
