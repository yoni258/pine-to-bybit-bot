"""Optional Telegram notifier.

``NullNotifier`` is a no-op (used when Telegram is not configured).
``TelegramNotifier`` posts short status texts to the Bot API. Any failure in
``send`` is logged and swallowed -- a notification problem must never break
trading.
"""

from __future__ import annotations

import logging

import httpx


class NullNotifier:
    """No-op notifier."""

    def send(self, text: str) -> None:
        return None


class TelegramNotifier:
    """Sends text messages to a Telegram chat via the Bot API."""

    def __init__(self, token: str, chat_id: str, client: httpx.Client | None = None):
        self._token = token
        self._chat_id = chat_id
        if client is None:
            self._client = httpx.Client()
            self._owns_client = True
        else:
            self._client = client
            self._owns_client = False

    def send(self, text: str) -> None:
        url = f"https://api.telegram.org/bot{self._token}/sendMessage"
        payload = {"chat_id": self._chat_id, "text": text}
        try:
            self._client.post(url, json=payload, timeout=5)
        except Exception as exc:  # noqa: BLE001 - never let a notifier raise
            # Log only the error type: httpx messages contain the URL with the bot token.
            logging.warning("Telegram send failed: %s", type(exc).__name__)

    def close(self) -> None:
        if self._owns_client:
            self._client.close()
