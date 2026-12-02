# pine-to-bybit-bot

A small, auditable bridge between TradingView strategy alerts and Bybit USDT
perpetual futures: TradingView fires a webhook, a Python FastAPI service
validates and deduplicates it, sizes the order against live exchange data, and
executes it through the Bybit V5 API - with paper trading, stop-losses, and
Telegram notifications built in.

## How it works

```
 TradingView (Pine strategy alert)
        |  POST /webhook  (JSON + passphrase)
        v
 FastAPI (app/main.py)
        |  validate -> Engine (app/engine.py)
        |  sizing (app/sizing.py)  +  Telegram (app/notify.py)
        v
 Bybit V5 API (app/exchange.py)
   - live: BybitExchange (pybit, testnet or mainnet)
   - DRY_RUN: PaperExchange (real public prices, in-memory positions)
```

## Features

- Passphrase check on every webhook (`hmac.compare_digest`, constant-time,
  mismatch -> HTTP 401).
- Optional symbol allow-list (`ALLOWED_SYMBOLS`).
- Duplicate protection: same signal `id` ignored for 10 minutes; same
  symbol + action within `DEDUPE_SECONDS` ignored (TradingView sometimes
  double-fires).
- Flip handling: an opposite entry closes the current position first and opens
  the new one - and sizing happens before anything is closed, so a sizing
  failure never leaves you flat.
- Sizing to the exchange's `qty_step` / `min_qty`, stop price snapped to
  `tick_size`, all in `decimal.Decimal` (never float).
- Stop-loss attached to every entry (per-signal or default; `0` = no stop).
- Isolated margin + leverage set before each entry (leverage 1..10).
- Paper mode (`DRY_RUN=true`): real live Bybit public prices, positions kept
  in memory, no API keys needed - safe to run out of the box.
- Optional Telegram notifications for every result; notifier errors never
  break trading.
- Test suite: `python -m pytest -q`.
- Verified end to end in paper mode against live Bybit prices (open, duplicate rejected, flip, close).

## Quick start

```bash
# 1. virtualenv (Python 3.10+; project tested on 3.12/3.14)
python -m venv .venv
.venv\Scripts\activate        # Windows   (Linux/macOS: source .venv/bin/activate)

# 2. dependencies
pip install -r requirements.txt

# 3. configuration
copy .env.example .env        # then edit WEBHOOK_PASSPHRASE at minimum

# 4. run
uvicorn app.main:create_app --factory --host 0.0.0.0 --port 8000
```

Send a test signal (default paper mode, no keys needed):

```bash
curl -X POST http://localhost:8000/webhook ^
  -H "Content-Type: application/json" ^
  -d "{\"passphrase\":\"change-me\",\"symbol\":\"BTCUSDT\",\"action\":\"buy\",\"order_usdt\":100,\"stop_loss_pct\":2,\"id\":\"demo-1\"}"
```

(Linux/macOS: use `curl ... \` line continuations instead of `^`.)
Expected: `{"status":"opened","message":"opened long BTCUSDT (...)","order_ids":[...]}`.

## TradingView setup (4 steps)

1. Open the Pine Editor, paste `pine/ema_cross_strategy.pine`, and set your
   passphrase (it must match `WEBHOOK_PASSPHRASE` on the server).
2. Add the strategy to a chart (e.g. BTCUSDT perpetual).
3. Create an alert: Condition = **All (chart)**.
4. In the alert settings: enable **Webhook URL** (`https://YOUR-SERVER/webhook`)
   and set **Message** to `{{strategy.order.alert_message}}`.

The alert JSON has the exact shape the server expects, with
`"action":"buy"` on a fast-over-slow cross and `"action":"sell"` on a
cross-under.

## Configuration

| Env var | Default | Description |
|---|---|---|
| `WEBHOOK_PASSPHRASE` | (required) | Shared secret; every webhook must carry it. |
| `DRY_RUN` | `true` | `true` = paper mode, no keys needed. |
| `BYBIT_TESTNET` | `true` | Use Bybit demo (testnet) endpoint. |
| `BYBIT_API_KEY` / `BYBIT_API_SECRET` | empty | Bybit V5 API keys (required if `DRY_RUN=false`). |
| `ORDER_USDT` | `100` | Default position notional in USDT. |
| `STOP_LOSS_PCT` | `2` | Default stop-loss percent (`0` = no stop). |
| `LEVERAGE` | `3` | Leverage set before each entry (1..10). |
| `ALLOWED_SYMBOLS` | empty | Comma-separated allow-list; empty = accept all. |
| `DEDUPE_SECONDS` | `5` | Throttle window for the same symbol + action. |
| `TELEGRAM_BOT_TOKEN` / `TELEGRAM_CHAT_ID` | empty | Optional Telegram notifications. |

## Safety notes

- Create the Bybit API key with **trade-only** permission - **no withdrawal
  permission, ever** - and IP-restrict it to your server's address.
- Start on **testnet** (`BYBIT_TESTNET=true`) before touching mainnet.
- Keep `DRY_RUN=true` until you have watched several real signals land as
  paper orders.
- This is an execution tool, not financial advice. No profit is promised;
  leveraged futures can lose more than the initial order notional.

## Margin mode note

The bot sets **isolated margin** before each entry. Bybit **Unified Trading
Accounts** manage margin mode at the account level, so if the exchange
refuses the margin-mode call, set the account (or the trading account used by
the API key) to isolated margin in the Bybit UI, or use a classic
(non-unified) account.

## Running tests

```bash
python -m pytest -q
```

## Deploy

### Docker

```bash
docker build -t pine-to-bybit-bot .
docker run -d --name pine-bot \
  --env-file .env \
  -p 8000:8000 \
  pine-to-bybit-bot
```

### systemd (Linux)

```bash
sudo useradd -r -s /usr/sbin/nologin pinebot
sudo cp -r . /opt/pine-to-bybit-bot
cd /opt/pine-to-bybit-bot
python -m venv .venv && .venv/bin/pip install -r requirements.txt
sudo chown -R pinebot:pinebot /opt/pine-to-bybit-bot
sudo cp deploy/pine-bot.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now pine-bot
journalctl -u pine-bot -f
```

The unit runs `/opt/pine-to-bybit-bot/.venv/bin/uvicorn
app.main:create_app --factory --host 0.0.0.0 --port 8000` as the non-root
user `pinebot`, loads `.env`, and restarts automatically on failure.

## License

MIT - see [LICENSE](LICENSE) (Copyright (c) 2026 Yura).
