"""Runtime settings loaded from the environment (python-dotenv).

Money values are ``decimal.Decimal``. Secrets (passphrase, API keys, the
Telegram token) are never logged and are only read from the environment /
``.env`` -- never stored or committed.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from decimal import Decimal

import dotenv

# String forms treated as "false" for boolean env vars.
_FALSE = {"false", "0", "no"}


def _as_bool(raw: str | None, default: bool = True) -> bool:
    """Parse a boolean env value; only 'false'/'0'/'no' (any case) are False."""
    if raw is None:
        return default
    return raw.strip().lower() not in _FALSE


def _as_decimal(raw: str | None, default: str) -> Decimal:
    return Decimal(raw if raw is not None and raw != "" else default)


@dataclass(frozen=True)
class Settings:
    """Immutable bot configuration (see ``from_env`` for env-var names)."""

    passphrase: str
    dry_run: bool = True
    testnet: bool = True
    api_key: str = ""
    api_secret: str = ""
    default_order_usdt: Decimal = Decimal(100)
    default_stop_loss_pct: Decimal = Decimal(2)
    leverage: int = 3
    allowed_symbols: frozenset[str] = field(default_factory=frozenset)
    dedupe_seconds: float = 5.0
    telegram_token: str = ""
    telegram_chat_id: str = ""

    @classmethod
    def from_env(cls) -> "Settings":
        """Build a Settings from the environment (and a .env file if present).

        Raises ``ValueError`` on a missing passphrase, an out-of-range
        LEVERAGE, or live trading (DRY_RUN false) without API credentials.
        """
        dotenv.load_dotenv()
        env = os.environ

        passphrase = (env.get("WEBHOOK_PASSPHRASE") or "").strip()
        if not passphrase:
            raise ValueError("WEBHOOK_PASSPHRASE is required and must be non-empty")

        dry_run = _as_bool(env.get("DRY_RUN"), default=True)
        testnet = _as_bool(env.get("BYBIT_TESTNET"), default=True)
        api_key = env.get("BYBIT_API_KEY") or ""
        api_secret = env.get("BYBIT_API_SECRET") or ""
        default_order_usdt = _as_decimal(env.get("ORDER_USDT"), "100")
        default_stop_loss_pct = _as_decimal(env.get("STOP_LOSS_PCT"), "2")
        leverage = int(env.get("LEVERAGE") or "3")
        if not 1 <= leverage <= 10:
            raise ValueError(f"LEVERAGE must be between 1 and 10, got {leverage}")
        allowed_raw = env.get("ALLOWED_SYMBOLS") or ""
        allowed_symbols = frozenset(
            part.strip().upper() for part in allowed_raw.split(",") if part.strip()
        )
        dedupe_seconds = float(env.get("DEDUPE_SECONDS") or "5")
        telegram_token = env.get("TELEGRAM_BOT_TOKEN") or ""
        telegram_chat_id = env.get("TELEGRAM_CHAT_ID") or ""

        if not dry_run and (not api_key or not api_secret):
            raise ValueError(
                "BYBIT_API_KEY and BYBIT_API_SECRET are required when DRY_RUN is false"
            )

        return cls(
            passphrase=passphrase,
            dry_run=dry_run,
            testnet=testnet,
            api_key=api_key,
            api_secret=api_secret,
            default_order_usdt=default_order_usdt,
            default_stop_loss_pct=default_stop_loss_pct,
            leverage=leverage,
            allowed_symbols=allowed_symbols,
            dedupe_seconds=dedupe_seconds,
            telegram_token=telegram_token,
            telegram_chat_id=telegram_chat_id,
        )
