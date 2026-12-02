"""Position sizing and stop price helpers.

Pure Decimal-only functions (no float). Used by the engine to convert an
order notional into a tradeable qty and an entry price into a stop price.
All division is done in an extended-precision context so rounding to
step/tick multiples is stable.
"""

from decimal import Decimal, ROUND_CEILING, ROUND_FLOOR, InvalidOperation, localcontext

# Working precision for intermediate division (well above the 28-digit
# default, far above anything an exchange will ever need).
_PREC = 50


class SizingError(ValueError):
    """Invalid sizing/stop inputs, or a result below the exchange minimum."""


def _as_decimal(value, name: str) -> Decimal:
    """Coerce an int/str/Decimal to Decimal; raise SizingError otherwise."""
    if isinstance(value, Decimal):
        return value
    try:
        return Decimal(value)
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SizingError(f"{name} must be a Decimal-compatible number, got {value!r}") from exc


def _round_to_multiple(value: Decimal, step: Decimal, rounding: str) -> Decimal:
    """Round value to a multiple of step, normalized to step's scale.

    The result has exactly the same number of decimals as step
    (e.g. Decimal("0.001"), never Decimal("0.0010000")).
    """
    with localcontext() as ctx:
        ctx.prec = _PREC
        multiple = (value / step).to_integral_value(rounding=rounding)
        return (multiple * step).quantize(step)


def calc_qty(order_usdt: Decimal, price: Decimal, qty_step: Decimal, min_qty: Decimal) -> Decimal:
    """qty = order_usdt / price, rounded DOWN to a multiple of qty_step.

    Raises SizingError if order_usdt <= 0, price <= 0, or result < min_qty.
    """
    order_usdt = _as_decimal(order_usdt, "order_usdt")
    price = _as_decimal(price, "price")
    qty_step = _as_decimal(qty_step, "qty_step")
    min_qty = _as_decimal(min_qty, "min_qty")

    if order_usdt <= 0:
        raise SizingError("order_usdt must be > 0")
    if price <= 0:
        raise SizingError("price must be > 0")
    if qty_step <= 0:
        raise SizingError("qty_step must be > 0")
    if min_qty < 0:
        raise SizingError("min_qty must be >= 0")

    with localcontext() as ctx:
        ctx.prec = _PREC
        raw_qty = order_usdt / price

    qty = _round_to_multiple(raw_qty, qty_step, ROUND_FLOOR)
    if qty < min_qty:
        raise SizingError(f"qty {qty} is below the exchange minimum qty {min_qty}")
    return qty


def calc_stop_price(entry: Decimal, side: str, stop_loss_pct: Decimal, tick_size: Decimal) -> Decimal | None:
    """Stop price for a position, snapped to tick_size.

    side 'long':  entry * (1 - pct/100), rounded DOWN to tick_size.
    side 'short': entry * (1 + pct/100), rounded UP to tick_size.

    pct == 0 -> None (no stop). pct < 0 or pct >= 100 -> SizingError.
    Unknown side -> SizingError.
    """
    entry = _as_decimal(entry, "entry")
    pct = _as_decimal(stop_loss_pct, "stop_loss_pct")
    tick_size = _as_decimal(tick_size, "tick_size")

    if pct < 0 or pct >= 100:
        raise SizingError("stop_loss_pct must be in [0, 100)")
    if pct == 0:
        return None
    if side not in ("long", "short"):
        raise SizingError(f"side must be 'long' or 'short', got {side!r}")
    if entry <= 0:
        raise SizingError("entry must be > 0")
    if tick_size <= 0:
        raise SizingError("tick_size must be > 0")

    with localcontext() as ctx:
        ctx.prec = _PREC
        if side == "long":
            raw = entry * (Decimal(100) - pct) / Decimal(100)
            rounding = ROUND_FLOOR
        else:
            raw = entry * (Decimal(100) + pct) / Decimal(100)
            rounding = ROUND_CEILING

    return _round_to_multiple(raw, tick_size, rounding)
