"""All settings for the XAUUSD bot in one place. Change values here, not in the code."""

# ---- Market ----
SYMBOL = "XAUUSD"          # Broker name for gold. Auto-detected if different (e.g. "XAUUSD.m", "GOLD").
TIMEFRAME = "H1"           # Candle size used by the strategy: M15, M30, H1, H4.

# ---- MetaTrader 5 ----
MT5_PATH = r"C:\Program Files\MetaTrader 5\terminal64.exe"  # Which of the installed terminals to use.
SERVER_UTC_OFFSET = 2      # Broker server time minus UTC, in hours (most brokers: 2 in winter, 3 in summer).
                           # The live runner auto-detects this when the market is open.
MAGIC = 770077             # ID stamped on this bot's orders so it only manages its own trades.

# ---- Strategy: trend filter + breakout ----
EMA_FAST = 50              # Trend: only buy when EMA_FAST > EMA_SLOW, only sell when below.
EMA_SLOW = 200
DONCHIAN = 20              # Entry: close breaks the highest high / lowest low of the last N bars.
ATR_PERIOD = 14
SL_ATR = 2.0               # Stop loss = SL_ATR x ATR away from entry.
TP_ATR = 4.5               # Take profit = TP_ATR x ATR away (4.5/2 = 2.25R reward:risk). 0 = no fixed target.
TRAIL_ATR = 0.0            # Trailing stop distance in ATR (follows price, only tightens). 0 = off.
ADX_MIN = 0                # Only enter when ADX (trend strength) >= this. 0 = off (tested: it hurt).
DAILY_EMA = 50             # Also require yesterday's daily close on the same side of the daily EMA(N). 0 = off.
# v2 (2026-12-13): TP 3.0 -> 4.5 and DAILY_EMA 0 -> 50, chosen by experiments.py (see README).
# Backtest-only switches, tested in round 4 and NOT adopted (live.py does not use them):
BREAKEVEN_R = 0.0          # Move stop to entry once profit reaches this many R. 0 = off. (mixed results)
WEEKEND_FLAT = False       # Close open trades Friday from 20:00 UTC. (cut returns in half)

# Only open new trades during London + New York (hours in UTC, start inclusive, end exclusive).
SESSION_START_UTC = 7
SESSION_END_UTC = 20

# ---- News filter (no NEW trades around big events; open trades keep their SL/TP) ----
NEWS_FILTER = True
NEWS_BEFORE_MIN = 30       # Block entries from 30 min before...
NEWS_AFTER_MIN = 60        # ...until 60 min after each event.
NEWS_CURRENCIES = ["USD"]
NEWS_IMPACT = ["High"]     # Forex Factory impact levels to respect ("High", "Medium").
NEWS_REFRESH_HOURS = 6     # Re-download the calendar this often.

# ---- Risk ----
RISK_PER_TRADE = 0.01      # 1% of equity lost if the stop is hit.
DAILY_LOSS_LIMIT = 0.03    # Stop opening trades for the day after -3% equity.
MAX_SPREAD = 0.60          # Skip entries if gold spread (ask - bid, in $) is wider than this.

# ---- Signals-only mode (signals.py, no MT5) ----
SIGNAL_EQUITY = 10_000     # Your account size, used to suggest a lot size in each alert.
CONTRACT_OZ = 100          # Ounces per 1.00 lot at your broker (almost always 100 for XAUUSD).
SIGNAL_POLL_SEC = 120      # How often to check for a newly closed candle.
SIGNAL_POPUP = True        # Windows pop-up notification + sound on every alert.

# ---- Backtest ----
BT_CASH = 10_000
BT_MARGIN = 0.01           # 1:100 leverage.
BT_SPREAD = 0.0001         # ~ $0.30-0.40 spread on gold, as a fraction of price.
BT_BARS = 20_000           # How many candles to pull from MT5 for backtesting (~3 years of H1).
