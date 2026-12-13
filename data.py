"""Load gold candles from MetaTrader 5, or from Yahoo Finance (gold futures) as a fallback.

All loaders return a DataFrame indexed by naive UTC time with Open, High, Low, Close, Volume.
"""
import time

import pandas as pd

import config as cfg

_TF = {"M15": "TIMEFRAME_M15", "M30": "TIMEFRAME_M30", "H1": "TIMEFRAME_H1", "H4": "TIMEFRAME_H4"}


# ---------------- MetaTrader 5 ----------------
def mt5_connect():
    """Start/attach to the MT5 terminal. Returns the MetaTrader5 module or raises."""
    import MetaTrader5 as mt5

    ok = mt5.initialize(path=cfg.MT5_PATH) if cfg.MT5_PATH else mt5.initialize()
    if not ok:
        raise RuntimeError(f"MT5 initialize failed: {mt5.last_error()}")
    if mt5.account_info() is None:
        raise RuntimeError("MT5 is running but no account is logged in.")
    return mt5


def resolve_symbol(mt5, preferred: str = cfg.SYMBOL) -> str:
    """Find the broker's gold symbol and make sure it is visible in Market Watch."""
    if mt5.symbol_info(preferred) is None:
        candidates = [s.name for s in (mt5.symbols_get("*XAU*") or []) if "USD" in s.name]
        if not candidates:
            raise RuntimeError("No XAUUSD-like symbol found at this broker.")
        preferred = sorted(candidates, key=len)[0]
    mt5.symbol_select(preferred, True)
    return preferred


def server_utc_offset(mt5, symbol: str) -> int:
    """Broker server time minus UTC, in hours. Uses a fresh tick if the market is open."""
    tick = mt5.symbol_info_tick(symbol)
    if tick is not None:
        diff = tick.time - time.time()
        hours = round(diff / 3600)
        if -12 <= hours <= 14 and abs(diff - hours * 3600) < 300:
            return hours
    return cfg.SERVER_UTC_OFFSET


def load_mt5(mt5, symbol: str, bars: int, timeframe: str = cfg.TIMEFRAME) -> pd.DataFrame:
    tf = getattr(mt5, _TF[timeframe])
    rates = mt5.copy_rates_from_pos(symbol, tf, 0, bars)
    if rates is None or len(rates) == 0:
        raise RuntimeError(f"No candles from MT5: {mt5.last_error()}")
    df = pd.DataFrame(rates)
    offset = server_utc_offset(mt5, symbol)
    df.index = pd.to_datetime(df["time"], unit="s") - pd.Timedelta(hours=offset)
    df = df.rename(columns={"open": "Open", "high": "High", "low": "Low", "close": "Close",
                            "tick_volume": "Volume"})
    return df[["Open", "High", "Low", "Close", "Volume"]]


# ---------------- Yahoo Finance fallback ----------------
def load_yahoo(timeframe: str = cfg.TIMEFRAME) -> pd.DataFrame:
    """Gold futures (GC=F). Hourly history is limited to ~730 days. Close to spot, not identical."""
    import yfinance as yf

    interval = {"M15": "15m", "M30": "30m", "H1": "1h", "H4": "1h"}[timeframe]
    period = "60d" if interval in ("15m", "30m") else "730d"
    df = yf.download("GC=F", period=period, interval=interval, auto_adjust=False, progress=False)
    if df.empty:
        raise RuntimeError("Yahoo Finance returned no data.")
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df.index = pd.to_datetime(df.index, utc=True).tz_convert(None)
    df = df[["Open", "High", "Low", "Close", "Volume"]].dropna()
    if timeframe == "H4":
        df = df.resample("4h").agg({"Open": "first", "High": "max", "Low": "min",
                                    "Close": "last", "Volume": "sum"}).dropna()
    return df


def load_history(bars: int = cfg.BT_BARS, source: str = "auto") -> tuple[pd.DataFrame, str]:
    """Return (candles, description of the source)."""
    if source in ("auto", "mt5"):
        try:
            mt5 = mt5_connect()
            try:
                sym = resolve_symbol(mt5)
                return load_mt5(mt5, sym, bars), f"MT5 {sym} {cfg.TIMEFRAME}"
            finally:
                mt5.shutdown()
        except Exception as exc:  # noqa: BLE001
            if source == "mt5":
                raise
            print(f"[data] MT5 unavailable ({exc}); falling back to Yahoo GC=F.")
    return load_yahoo(), f"Yahoo GC=F (gold futures) {cfg.TIMEFRAME}"
