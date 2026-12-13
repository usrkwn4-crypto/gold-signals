"""Backtest the XAUUSD strategy.

Usage:
    python backtest.py                 # MT5 history if available, else Yahoo gold futures
    python backtest.py --source yahoo  # force Yahoo
    python backtest.py --source mt5    # force MT5

Prints stats for the full period, plus an in-sample (first 70%) vs out-of-sample (last 30%)
split so you can see whether the edge holds on data the settings were not tuned on.
Saves an interactive chart to reports/backtest.html.
"""
import argparse
import os
import warnings

from backtesting import Backtest, Strategy

import config as cfg
from data import load_history
from risk import DailyLossGuard, trail_stop
from strategy import add_signals

warnings.filterwarnings("ignore")

KEYS = ["Return [%]", "Buy & Hold Return [%]", "Max. Drawdown [%]", "# Trades", "Win Rate [%]",
        "Profit Factor", "Expectancy [%]", "Sharpe Ratio", "Calmar Ratio"]


class GoldBreakout(Strategy):
    sl_atr = cfg.SL_ATR
    tp_atr = cfg.TP_ATR
    trail_atr = cfg.TRAIL_ATR
    be_r = cfg.BREAKEVEN_R
    weekend_flat = cfg.WEEKEND_FLAT

    def init(self):
        self.guard = DailyLossGuard()
        self.risk_dist = 0.0  # initial stop distance of the open trade (1R), in $

    def next(self):
        price, atr_value = self.data.Close[-1], self.data.ATR[-1]
        now = self.data.index[-1]
        if self.position:
            if self.weekend_flat and now.weekday() == 4 and now.hour >= 20:
                self.position.close()
                return
            for t in self.trades:
                side = 1 if t.is_long else -1
                if self.be_r and self.risk_dist and side * (price - t.entry_price) >= self.be_r * self.risk_dist:
                    t.sl = max(t.sl, t.entry_price) if side == 1 else min(t.sl, t.entry_price)
                if self.trail_atr:
                    t.sl = trail_stop(side, t.sl, price, atr_value, self.trail_atr)
            return
        if self.weekend_flat and now.weekday() == 4 and now.hour >= 20:
            return
        sig = int(self.data.Signal[-1])
        if sig == 0 or not self.guard.allowed(self.data.index[-1].date(), self.equity):
            return
        stop_dist = self.sl_atr * atr_value
        sl = price - sig * stop_dist
        tp = price + sig * self.tp_atr * atr_value if self.tp_atr else None
        units = int(self.equity * cfg.RISK_PER_TRADE / stop_dist)  # units = troy ounces
        if units < 1:
            return
        self.risk_dist = stop_dist
        (self.buy if sig == 1 else self.sell)(size=units, sl=sl, tp=tp)


def apply_news_filter(df, enabled: bool = cfg.NEWS_FILTER):
    """Zero out signals whose entry would fall in a FOMC/NFP window (historical proxy)."""
    if not enabled:
        return df
    from news import historical_block_mask
    out = df.copy()
    out.loc[historical_block_mask(out.index), "Signal"] = 0
    return out


def make_bt(df, spread=cfg.BT_SPREAD):
    return Backtest(df, GoldBreakout, cash=cfg.BT_CASH, margin=cfg.BT_MARGIN,
                    spread=spread, commission=0.0, exclusive_orders=True,
                    finalize_trades=True)


def run(df, label=None, spread=cfg.BT_SPREAD, **exit_params):
    bt = make_bt(df, spread)
    stats = bt.run(**exit_params)
    if label:
        print(f"\n=== {label} ===")
        print(f"  {'Period':<24} {stats['Start']} -> {stats['End']}")
        for k in KEYS:
            v = stats.get(k)
            print(f"  {k:<24} {v:.2f}" if isinstance(v, float) else f"  {k:<24} {v}")
    return bt, stats


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", choices=["auto", "mt5", "yahoo"], default="auto")
    args = ap.parse_args()

    raw, source = load_history(source=args.source)
    df = apply_news_filter(add_signals(raw).dropna())
    print(f"Data: {source} | {len(df)} candles | {df.index[0]} -> {df.index[-1]} (UTC)")
    print(f"News filter: {'on (FOMC + NFP proxy)' if cfg.NEWS_FILTER else 'off'}")

    bt, _ = run(df, "FULL PERIOD")
    cut = int(len(df) * 0.7)
    run(df.iloc[:cut], "IN-SAMPLE (first 70%)")
    run(df.iloc[cut:], "OUT-OF-SAMPLE (last 30%)")

    os.makedirs("reports", exist_ok=True)
    bt.plot(filename="reports/backtest.html", open_browser=False)
    print("\nChart saved to reports/backtest.html")


if __name__ == "__main__":
    main()
