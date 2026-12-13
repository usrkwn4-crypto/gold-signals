"""Signals-only XAUUSD bot: no MT5, no broker login. You place the trades yourself.

Every closed H1 candle it:
  1. downloads gold futures candles (Yahoo GC=F, free, ~10-15 min delayed) - the same data
     every backtest was run on, so the signals match the tested strategy exactly;
  2. runs strategy v2 + news filter;
  3. on a signal, alerts you (console + Windows pop-up + sound) with entry, stop, target and
     a suggested lot size, all converted to SPOT XAUUSD prices (live spot from gold-api.com);
  4. tracks that signal like the backtest does (one at a time) and alerts when the stop or
     target is hit.
Everything is logged to reports/signals.csv.

Usage:
    python signals.py            # run forever
    python signals.py --once     # check the latest closed candle once and exit
    python signals.py --test     # send a test alert so you know pop-ups work
"""
import argparse
import csv
import json
import logging
import math
import os
import subprocess
import time
import warnings
from datetime import datetime, timezone

# Silence yfinance's "curl_cffi not available" notice (that package can't load from this folder).
warnings.filterwarnings("ignore")
logging.getLogger("yfinance").setLevel(logging.ERROR)

import pandas as pd
import requests

import config as cfg
import news
import notify
from data import load_yahoo
from strategy import add_signals

STATE = os.path.join("data", "signal_state.json")
LOG = os.path.join("reports", "signals.csv")
BAR = pd.Timedelta(hours=1)


# ---------------------------------------------------------------- helpers
def now_utc() -> pd.Timestamp:
    return pd.Timestamp.now(tz="UTC").tz_localize(None)


def say(msg: str):
    print(f"{datetime.now(timezone.utc):%Y-%m-%d %H:%M}Z  {msg}", flush=True)


def spot_price() -> float | None:
    try:
        r = requests.get("https://api.gold-api.com/price/XAU", timeout=15,
                         headers={"User-Agent": "Mozilla/5.0 gold-signals"})
        return float(r.json()["price"])
    except Exception:  # noqa: BLE001
        return None


def lots_for(stop_dist: float) -> float:
    risk = cfg.SIGNAL_EQUITY * cfg.RISK_PER_TRADE
    lots = math.floor(risk / (stop_dist * cfg.CONTRACT_OZ) / 0.01) * 0.01
    return round(lots, 2)


def load_state() -> dict:
    if os.path.exists(STATE):
        with open(STATE, encoding="utf-8") as f:
            return json.load(f)
    return {"last_bar": None, "open": None}


def save_state(state: dict):
    os.makedirs("data", exist_ok=True)
    with open(STATE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def log_row(row: dict):
    os.makedirs("reports", exist_ok=True)
    fields = ["time_utc", "event", "side", "candle_utc", "entry_spot", "sl_spot", "tp_spot",
              "stop_$", "target_$", "lots", "risk_$", "futures_close", "spot_offset", "note"]
    new = not os.path.exists(LOG)
    with open(LOG, "a", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        if new:
            w.writeheader()
        w.writerow({k: row.get(k, "") for k in fields})


# ---------------------------------------------------------------- alerts
_PS_TOAST = r"""
[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null
$t = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02)
$x = $t.GetElementsByTagName('text')
$x.Item(0).AppendChild($t.CreateTextNode($env:TOAST_TITLE)) > $null
$x.Item(1).AppendChild($t.CreateTextNode($env:TOAST_BODY)) > $null
$app = '{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'
[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($app).Show([Windows.UI.Notifications.ToastNotification]::new($t))
"""


IN_CLOUD = bool(os.environ.get("GITHUB_ACTIONS"))


def alert(title: str, body: str) -> bool:
    """Console + Telegram + Windows pop-up. Returns True if Telegram accepted the message."""
    say(f"*** {title} *** {body}")
    sent = notify.send(f"🟡 {title}\n" + body.replace(" | ", "\n"))
    if not cfg.SIGNAL_POPUP or os.name != "nt" or IN_CLOUD:
        return sent
    try:
        import winsound
        winsound.MessageBeep(winsound.MB_ICONEXCLAMATION)
    except Exception:  # noqa: BLE001
        pass
    try:
        env = {**os.environ, "TOAST_TITLE": title, "TOAST_BODY": body}
        subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", _PS_TOAST],
                       env=env, timeout=20, capture_output=True)
    except Exception as exc:  # noqa: BLE001
        say(f"(pop-up failed: {exc})")
    return sent


# ---------------------------------------------------------------- core
def closed_candles() -> pd.DataFrame:
    from backtest import apply_news_filter  # same FOMC/NFP proxy the backtest used
    df = apply_news_filter(add_signals(load_yahoo()).dropna())
    return df[df.index + BAR <= now_utc()]          # drop the candle that is still forming


def check_open_trade(state: dict, new_bars: pd.DataFrame):
    """Walk the candles since the signal; report SL/TP hits like the backtest would."""
    o = state["open"]
    if not o:
        return
    side = o["side_n"]
    for t, bar in new_bars.iterrows():
        hit_sl = bar["Low"] <= o["sl_f"] if side == 1 else bar["High"] >= o["sl_f"]
        hit_tp = bar["High"] >= o["tp_f"] if side == 1 else bar["Low"] <= o["tp_f"]
        if hit_sl or hit_tp:
            result = "STOP LOSS hit (-1R)" if hit_sl else f"TARGET hit (+{cfg.TP_ATR / cfg.SL_ATR:.2f}R)"
            alert(f"XAUUSD {o['side']} closed: {result}",
                  f"Signal from {o['candle']} UTC. Entry {o['entry_spot']:.2f}, "
                  f"{'SL ' + format(o['sl_spot'], '.2f') if hit_sl else 'TP ' + format(o['tp_spot'], '.2f')}.")
            log_row({"time_utc": f"{now_utc():%Y-%m-%d %H:%M}", "event": "SL" if hit_sl else "TP",
                     "side": o["side"], "candle_utc": f"{t:%Y-%m-%d %H:%M}",
                     "note": "both hit in one candle: counted as SL" if hit_sl and hit_tp else ""})
            state["open"] = None
            return


def market_closed(t: pd.Timestamp) -> bool:
    """Gold weekend break: Friday 22:00 UTC to Sunday 23:00 UTC (the extra hour covers the data delay)."""
    wd = t.weekday()
    return (wd == 4 and t.hour >= 22) or wd == 5 or (wd == 6 and t.hour < 23)


def next_close_due(state: dict) -> pd.Timestamp | None:
    """When the next H1 candle after the last processed one closes (None = check now)."""
    return pd.Timestamp(state["last_bar"]) + 2 * BAR if state["last_bar"] else None


def process(state: dict) -> dict:
    due = next_close_due(state)
    if due is not None and (now_utc() < due or market_closed(now_utc())):
        return state  # nothing new can exist yet: don't hit Yahoo (avoids rate limits)
    df = closed_candles()
    last_t = df.index[-1]
    if state["last_bar"] == str(last_t):
        return state
    since = df[df.index > pd.Timestamp(state["last_bar"])] if state["last_bar"] else df.iloc[-1:]
    check_open_trade(state, since)

    bar = df.iloc[-1]
    state["last_bar"] = str(last_t)
    sig = int(bar["Signal"])
    trend = ("UP" if bar["EMAfast"] > bar["EMAslow"] else "DOWN")
    say(f"Candle {last_t:%a %d %b %H:%M} UTC closed {bar['Close']:.2f} | H1 trend {trend} | "
        f"buy above {bar['DonHigh']:.2f} / sell below {bar['DonLow']:.2f} | signal {sig:+d}")
    state["summary"] = (f"Last candle {last_t:%a %d %b %H:%M} UTC: {bar['Close']:.2f} (futures)\n"
                        f"H1 trend {trend}\nBuy above {bar['DonHigh']:.2f} / sell below {bar['DonLow']:.2f}")
    if sig == 0:
        return state
    if state["open"]:
        say(f"Signal ignored: still in the {state['open']['side']} from {state['open']['candle']} UTC.")
        return state
    # Live calendar (adds CPI, PCE...): blocked at the candle close or right now.
    ev = news.blocked((last_t + BAR).tz_localize("UTC").to_pydatetime()) or news.blocked()
    if ev:
        say(f"Signal ignored: news filter ({ev['title']}).")
        return state

    side = "BUY" if sig == 1 else "SELL"
    stop_d, tgt_d = cfg.SL_ATR * bar["ATR"], cfg.TP_ATR * bar["ATR"]
    spot = spot_price()
    offset = (spot - bar["Close"]) if spot else 0.0
    entry_spot = spot if spot else bar["Close"]
    sl_spot, tp_spot = entry_spot - sig * stop_d, entry_spot + sig * tgt_d
    lots = lots_for(stop_d)
    risk = lots * stop_d * cfg.CONTRACT_OZ
    age_min = (now_utc() - (last_t + BAR)).total_seconds() / 60
    state["open"] = {"side": side, "side_n": sig, "candle": f"{last_t:%Y-%m-%d %H:%M}",
                     "sl_f": bar["Close"] - sig * stop_d, "tp_f": bar["Close"] + sig * tgt_d,
                     "entry_spot": entry_spot, "sl_spot": sl_spot, "tp_spot": tp_spot}
    alert(f"XAUUSD {side} signal",
          f"Entry ~{entry_spot:.2f} | SL {sl_spot:.2f} ({stop_d:.2f}$) | TP {tp_spot:.2f} ({tgt_d:.2f}$) | "
          f"{lots:.2f} lots risks ~${risk:.0f}" + (f" | data {age_min:.0f} min old" if age_min > 20 else ""))
    say("Tip: use the $ distances on your broker's live price - spot sources differ by a few cents.")
    log_row({"time_utc": f"{now_utc():%Y-%m-%d %H:%M}", "event": "SIGNAL", "side": side,
             "candle_utc": state["open"]["candle"], "entry_spot": round(entry_spot, 2),
             "sl_spot": round(sl_spot, 2), "tp_spot": round(tp_spot, 2), "stop_$": round(stop_d, 2),
             "target_$": round(tgt_d, 2), "lots": lots, "risk_$": round(risk, 2),
             "futures_close": round(bar["Close"], 2), "spot_offset": round(offset, 2),
             "note": "" if spot else "spot unavailable: levels in futures prices"})
    return state


def heartbeat(state: dict):
    """One Telegram 'still alive' message per trading day, after 07:00 UTC."""
    n = now_utc()
    today = f"{n:%Y-%m-%d}"
    if not notify.enabled() or n.weekday() >= 5 or n.hour < 7 or state.get("heartbeat") == today:
        return
    o = state.get("open")
    trade = (f"Open: {o['side']} from {o['candle']} UTC, SL {o['sl_spot']:.2f} / TP {o['tp_spot']:.2f}"
             if o else "No open signal.")
    nxt = news.next_event()
    nxt_txt = f"Next news block: {nxt['title']} {nxt['when']:%a %d %b %H:%M} UTC" if nxt else ""
    if notify.send("🟢 Gold signals bot is running\n" + (state.get("summary") or "") + f"\n{trade}\n{nxt_txt}"):
        state["heartbeat"] = today


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--test", action="store_true", help="send a test alert and exit")
    args = ap.parse_args()
    if args.test:
        if IN_CLOUD and not notify.enabled():
            raise SystemExit("TEST FAILED: TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID secrets are missing or empty.")
        sent = alert("XAUUSD test alert", "If you got this, signal alerts work.")
        if notify.enabled():
            if not sent:   # makes the GitHub run red instead of a misleading green tick
                raise SystemExit("TEST FAILED: Telegram refused the message (see the error above). "
                             "Check the bot token, the chat ID, and that you pressed Start in your bot.")
            say("Telegram accepted the test message.")
        return

    say(f"Gold signals running | strategy v2 + news filter | risk {cfg.RISK_PER_TRADE:.0%} of "
        f"${cfg.SIGNAL_EQUITY:,} | checks every {cfg.SIGNAL_POLL_SEC}s | Ctrl+C to stop")
    nxt = news.next_event()
    if nxt:
        say(f"Next news block: {nxt['title']} {nxt['when']:%a %d %b %H:%M} UTC")
    state = load_state()
    if state.get("open"):
        o = state["open"]
        say(f"Tracking open {o['side']} from {o['candle']} UTC: SL {o['sl_spot']:.2f} / TP {o['tp_spot']:.2f}")
    status_at = 0.0
    while True:
        try:
            state = process(state)
            if state.get("fails", 0) >= 3:
                notify.send("✅ Gold signals bot: data is loading again.")
            state["fails"] = 0
        except Exception as exc:  # noqa: BLE001  (network hiccups must not kill the loop)
            state["fails"] = state.get("fails", 0) + 1
            say(f"Check failed ({state['fails']}x), will retry: {type(exc).__name__}: {exc}")
            if state["fails"] == 3:
                notify.send(f"⚠️ Gold signals bot: 3 checks in a row failed.\n{type(exc).__name__}: {exc}\n"
                            "Signals may be missed until data loads again.")
        heartbeat(state)
        save_state(state)
        if args.once:
            break
        if time.time() - status_at > 3600:  # hourly "still alive" line
            due = next_close_due(state)
            n = now_utc()
            if market_closed(n):  # next Sunday 23:00 UTC reopen, first candle closes at midnight
                reopen = (n + pd.Timedelta(days=(6 - n.weekday()) % 7)).normalize() + pd.Timedelta(hours=23)
                due = max(due, reopen + BAR) if due is not None else reopen + BAR
            when = (f"{max(due, n):%a %d %b %H:%M} UTC (+~15 min data delay)" if due is not None else "now")
            say(f"Waiting. Last candle checked: {state['last_bar'] or '-'} UTC. Next check: {when}. "
                f"Gold is closed Fri 22:00 - Sun 23:00 UTC.")
            status_at = time.time()
        try:
            time.sleep(cfg.SIGNAL_POLL_SEC)
        except KeyboardInterrupt:
            say("Stopped.")
            break


if __name__ == "__main__":
    main()
