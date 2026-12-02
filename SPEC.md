# pine-to-bybit-bot - project spec

Public portfolio demo: TradingView (Pine Script) alert -> webhook -> Python server -> Bybit USDT perpetual futures (V5 API, testnet by default).

Rules for everyone working here:
- Code, comments, docs: English only, ASCII only.
- Python 3.14. Use the project venv: `.venv/Scripts/python`. Run tests: `.venv/Scripts/python -m pytest -q`.
- Do NOT open or read any file outside this folder.
- No real keys anywhere. Secrets only via environment / .env (never committed).
- Money math uses `decimal.Decimal`, never float.

## Layout

```
app/__init__.py
app/config.py     Settings dataclass loaded from env (python-dotenv)
app/models.py     Signal (pydantic model of the webhook JSON)
app/sizing.py     calc_qty, calc_stop_price (pure functions)
app/exchange.py   Instrument, Position, ExchangeClient Protocol, FakeExchange, PaperExchange, BybitExchange
app/engine.py     Engine.handle(signal) -> Result; duplicate protection
app/notify.py     optional Telegram notifier
app/main.py       FastAPI app: POST /webhook, GET /health
tests/...
pine/ema_cross_strategy.pine
README.md, .env.example, requirements.txt, Dockerfile, deploy/pine-bot.service, LICENSE (MIT), .gitignore
```

## Webhook JSON (TradingView alert message)

```json
{"passphrase": "...", "symbol": "BTCUSDT", "action": "buy", "order_usdt": 100, "stop_loss_pct": 2, "id": "optional-unique-id"}
```
- action: "buy" (open long), "sell" (open short), "close" (close any position).
- order_usdt: position notional in USDT (optional, default from settings).
- stop_loss_pct: optional, default from settings; 0 = no stop.

## Behaviour
- Wrong passphrase -> HTTP 401 (compare with hmac.compare_digest).
- Symbol not in ALLOWED_SYMBOLS (if the list is set) -> rejected.
- buy: long already open -> ignored; short open -> close it, then open long. sell: mirror.
- close: no position -> ignored; else reduce-only market order for the full size.
- Before opening: set isolated margin + leverage (LEVERAGE, 1..10).
- Duplicates: same `id` seen in the last 10 minutes -> ignored; same symbol+action within DEDUPE_SECONDS (default 5) -> ignored.
- Every result is logged and (if configured) sent to Telegram. Telegram errors never break trading.
- DRY_RUN=true (default) -> PaperExchange: real public Bybit prices, positions kept in memory, no keys needed.
