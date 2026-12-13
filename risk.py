"""Position sizing and daily loss guard."""
import math
from datetime import date

import config as cfg


def stop_and_target(side: int, entry: float, atr_value: float) -> tuple[float, float | None]:
    """Stop loss and take profit (None if TP_ATR is 0) for side 1 (buy) or -1 (sell)."""
    sl = entry - side * cfg.SL_ATR * atr_value
    tp = entry + side * cfg.TP_ATR * atr_value if cfg.TP_ATR else None
    return sl, tp


def trail_stop(side: int, current_sl: float | None, price: float, atr_value: float,
               trail_atr: float) -> float | None:
    """Move the stop to price -/+ trail_atr*ATR, but only ever in the trade's favour."""
    candidate = price - side * trail_atr * atr_value
    if current_sl is None:
        return candidate
    return max(current_sl, candidate) if side == 1 else min(current_sl, candidate)


def lots_for_risk(risk_money: float, loss_per_lot: float, vol_min: float, vol_max: float,
                  vol_step: float) -> float:
    """Largest lot size, rounded DOWN to the broker's step, whose stop-out loss <= risk_money.

    Returns 0.0 if even the minimum lot would risk too much (we never round up past the risk).
    """
    if loss_per_lot <= 0:
        return 0.0
    raw = risk_money / loss_per_lot
    lots = math.floor(raw / vol_step) * vol_step
    lots = min(lots, vol_max)
    if lots < vol_min:
        return 0.0
    decimals = max(0, -int(math.floor(math.log10(vol_step)))) if vol_step < 1 else 0
    return round(lots, decimals)


class DailyLossGuard:
    """Blocks new trades for the rest of the UTC day once equity drops DAILY_LOSS_LIMIT."""

    def __init__(self, limit: float = cfg.DAILY_LOSS_LIMIT):
        self.limit = limit
        self.day: date | None = None
        self.start_equity = 0.0

    def allowed(self, today: date, equity: float) -> bool:
        if today != self.day:
            self.day, self.start_equity = today, equity
        return equity > self.start_equity * (1 - self.limit)
