"""FastAPI app: ``POST /webhook`` and ``GET /health``.

Run with ``uvicorn app.main:create_app --factory``. The webhook validates the
body into a ``Signal`` (invalid -> 422), checks the passphrase in constant
time (mismatch -> 401), then dispatches to the engine. The passphrase and API
keys are never logged.
"""

from __future__ import annotations

import hmac

from fastapi import FastAPI, HTTPException

from app.config import Settings
from app.engine import Engine
from app.models import Signal
from app.notify import NullNotifier, TelegramNotifier


def create_app(settings: Settings | None = None, exchange=None, notifier=None) -> FastAPI:
    if settings is None:
        settings = Settings.from_env()

    if exchange is None:
        if settings.dry_run:
            from app.exchange import PaperExchange

            exchange = PaperExchange()
        else:
            from app.exchange import BybitExchange

            exchange = BybitExchange(
                settings.api_key, settings.api_secret, testnet=settings.testnet
            )

    if notifier is None:
        if settings.telegram_token and settings.telegram_chat_id:
            notifier = TelegramNotifier(settings.telegram_token, settings.telegram_chat_id)
        else:
            notifier = NullNotifier()

    engine = Engine(exchange, settings, notifier=notifier)
    app = FastAPI(title="pine-to-bybit-bot")

    @app.post("/webhook")
    def webhook(signal: Signal) -> dict:
        expected = settings.passphrase.encode("utf-8")
        if not hmac.compare_digest(signal.passphrase.encode("utf-8"), expected):
            raise HTTPException(status_code=401, detail="bad passphrase")
        result = engine.handle(signal)
        return {
            "status": result.status,
            "message": result.message,
            "order_ids": result.order_ids,
        }

    @app.get("/health")
    def health() -> dict:
        return {
            "status": "ok",
            "dry_run": settings.dry_run,
            "testnet": settings.testnet,
        }

    return app
