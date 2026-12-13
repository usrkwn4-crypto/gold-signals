"""Strategy logic shared by the backtester and the live runner.

Input: DataFrame of candles indexed by UTC time with Open, High, Low, Close columns.
Output: same frame plus indicator columns and a Signal column (1 buy, -1 sell, 0 nothing).
"""
import numpy as np
import pandas as pd

import config as cfg


def ema(series: pd.Series, n: int) -> pd.Series:
    return series.ewm(span=n, adjust=False).mean()


def true_range(df: pd.DataFrame) -> pd.Series:
    prev_close = df["Close"].shift(1)
    return pd.concat(
        [df["High"] - df["Low"], (df["High"] - prev_close).abs(), (df["Low"] - prev_close).abs()],
        axis=1,
    ).max(axis=1)


def atr(df: pd.DataFrame, n: int) -> pd.Series:
    return true_range(df).ewm(alpha=1 / n, adjust=False).mean()


def adx(df: pd.DataFrame, n: int = 14) -> pd.Series:
    """Average Directional Index: trend strength (0-100), direction-neutral."""
    up = df["High"].diff()
    down = -df["Low"].diff()
    plus_dm = pd.Series(np.where((up > down) & (up > 0), up, 0.0), index=df.index)
    minus_dm = pd.Series(np.where((down > up) & (down > 0), down, 0.0), index=df.index)
    tr = true_range(df).ewm(alpha=1 / n, adjust=False).mean()
    plus_di = 100 * plus_dm.ewm(alpha=1 / n, adjust=False).mean() / tr
    minus_di = 100 * minus_dm.ewm(alpha=1 / n, adjust=False).mean() / tr
    dx = 100 * (plus_di - minus_di).abs() / (plus_di + minus_di).replace(0, np.nan)
    return dx.ewm(alpha=1 / n, adjust=False).mean()


def daily_trend(df: pd.DataFrame, n: int) -> pd.Series:
    """+1 / -1 if YESTERDAY's daily close was above / below the daily EMA(n). No look-ahead."""
    daily_close = df["Close"].resample("1D").last().dropna()
    d_ema = ema(daily_close, n)
    trend = np.sign(daily_close - d_ema).shift(1)  # only use completed days
    return trend.reindex(df.index.normalize()).set_axis(df.index).fillna(0)


def default_params() -> dict:
    return {
        "ema_fast": cfg.EMA_FAST,
        "ema_slow": cfg.EMA_SLOW,
        "donchian": cfg.DONCHIAN,
        "atr_period": cfg.ATR_PERIOD,
        "adx_min": cfg.ADX_MIN,
        "daily_ema": cfg.DAILY_EMA,
        "session_start": cfg.SESSION_START_UTC,
        "session_end": cfg.SESSION_END_UTC,
    }


def add_signals(df: pd.DataFrame, params: dict | None = None) -> pd.DataFrame:
    p = {**default_params(), **(params or {})}
    out = df.copy()
    out["EMAfast"] = ema(out["Close"], p["ema_fast"])
    out["EMAslow"] = ema(out["Close"], p["ema_slow"])
    out["ATR"] = atr(out, p["atr_period"])
    out["ADX"] = adx(out)
    # Channel of the PREVIOUS N bars, so the current bar can break it.
    out["DonHigh"] = out["High"].rolling(p["donchian"]).max().shift(1)
    out["DonLow"] = out["Low"].rolling(p["donchian"]).min().shift(1)

    hours = out.index.hour
    ok = (hours >= p["session_start"]) & (hours < p["session_end"])
    if p["adx_min"]:
        ok &= out["ADX"] >= p["adx_min"]

    uptrend = out["EMAfast"] > out["EMAslow"]
    downtrend = out["EMAfast"] < out["EMAslow"]
    if p["daily_ema"]:
        d = daily_trend(out, p["daily_ema"])
        uptrend &= d > 0
        downtrend &= d < 0

    long_sig = ok & uptrend & (out["Close"] > out["DonHigh"])
    short_sig = ok & downtrend & (out["Close"] < out["DonLow"])

    out["Signal"] = np.where(long_sig, 1, np.where(short_sig, -1, 0))
    # No signals until the slow EMA has enough history.
    out.iloc[: p["ema_slow"], out.columns.get_loc("Signal")] = 0
    return out
