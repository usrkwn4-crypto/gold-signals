"""Build a one-page XAUUSD dashboard: reports/dashboard.html

    python dashboard.py

Sections (each one fails gracefully if its source is down):
  * Bot status: H1 + daily trend, current signal, breakout levels, ATR (same code as the bot)
  * Macro drivers: gold vs DXY and US 10Y real yield (FRED DFII10), 1y charts + 20-day changes
  * COT: managed-money net position in COMEX gold futures (CFTC, weekly)
  * High-impact USD news this week and next (Forex Factory feed)
  * Lot-size calculator and journal summary
"""
import html
import os
from datetime import datetime, timezone
from io import StringIO

import pandas as pd
import requests

import config as cfg
from strategy import add_signals

HDR = {"User-Agent": "Mozilla/5.0 gold-dashboard"}
OUT = os.path.join("reports", "dashboard.html")


# ---------------------------------------------------------------- data
def safe(fn):
    try:
        return fn(), None
    except Exception as exc:  # noqa: BLE001
        return None, f"{type(exc).__name__}: {exc}"


def yahoo_daily(ticker: str) -> pd.Series:
    import yfinance as yf
    df = yf.download(ticker, period="1y", interval="1d", auto_adjust=False, progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    s = df["Close"].dropna()
    s.index = pd.to_datetime(s.index).tz_localize(None)
    return s


def fred(series_id: str) -> pd.Series:
    r = requests.get(f"https://fred.stlouisfed.org/graph/fredgraph.csv?id={series_id}",
                     headers=HDR, timeout=30)
    r.raise_for_status()
    df = pd.read_csv(StringIO(r.text), index_col=0, parse_dates=True)
    s = pd.to_numeric(df.iloc[:, 0], errors="coerce").dropna()
    return s[s.index >= s.index[-1] - pd.Timedelta(days=365)]


def cot_gold() -> pd.DataFrame:
    url = ("https://publicreporting.cftc.gov/resource/72hh-3qpy.json?"
           "$where=cftc_contract_market_code='088691'&$order=report_date_as_yyyy_mm_dd DESC&$limit=52")
    r = requests.get(url, headers=HDR, timeout=30)
    r.raise_for_status()
    df = pd.DataFrame(r.json())
    df["date"] = pd.to_datetime(df["report_date_as_yyyy_mm_dd"])
    for c in ("m_money_positions_long_all", "m_money_positions_short_all", "open_interest_all"):
        df[c] = pd.to_numeric(df[c])
    df["net"] = df["m_money_positions_long_all"] - df["m_money_positions_short_all"]
    return df.sort_values("date").set_index("date")


def calendar() -> pd.DataFrame:
    """Uses the bot's news cache (refreshed every NEWS_REFRESH_HOURS) so the free feed isn't hit twice."""
    import json
    import news
    news.load_events()                      # downloads only if the cache is stale
    rows = []
    if os.path.exists(news.CACHE):
        with open(news.CACHE, encoding="utf-8") as f:
            rows = json.load(f).get("events", [])
    if not rows:
        raise RuntimeError("calendar feed unavailable (it limits how often it can be fetched; try again later)")
    df = pd.DataFrame(rows).drop_duplicates(["title", "date"])
    df["when"] = pd.to_datetime(df["date"], utc=True)
    df = df[(df["country"] == "USD") & (df["impact"] == "High")]
    return df.sort_values("when")


def bot_status() -> dict:
    path = os.path.join("data", "gold_history.csv")
    if os.path.exists(path) and (datetime.now().timestamp() - os.path.getmtime(path)) < 6 * 3600:
        raw = pd.read_csv(path, index_col=0, parse_dates=True)
    else:
        from data import load_history
        raw, _ = load_history(source="yahoo")
        os.makedirs("data", exist_ok=True)
        raw.to_csv(path)
    from backtest import apply_news_filter  # same signals the bot sends (news filter included)
    df = apply_news_filter(add_signals(raw).dropna())
    last = df.iloc[-1]
    from strategy import daily_trend
    d = int(daily_trend(df, cfg.DAILY_EMA).iloc[-1]) if cfg.DAILY_EMA else 0
    return {
        "time": df.index[-1], "close": last["Close"], "atr": last["ATR"],
        "h1": 1 if last["EMAfast"] > last["EMAslow"] else -1, "daily": d,
        "signal": int(last["Signal"]), "don_high": last["DonHigh"], "don_low": last["DonLow"],
        "history": signal_history(df),
    }


def lots_for(stop_d: float) -> float:
    """Same sizing as signals.py: risk RISK_PER_TRADE of SIGNAL_EQUITY, rounded down to 0.01 lot."""
    if stop_d <= 0:
        return 0.0
    raw = cfg.SIGNAL_EQUITY * cfg.RISK_PER_TRADE / (stop_d * cfg.CONTRACT_OZ)
    return int(raw / 0.01 + 1e-9) * 0.01


def signal_history(df: pd.DataFrame, n=12) -> list[dict]:
    """Replay the bot's rules: one signal at a time, entry at signal close, SL/TP from ATR,
    walk later candles until SL or TP (both in one candle = SL, like the bot)."""
    out, open_until = [], None
    idx = df.index
    for i in range(len(df)):
        sig = int(df["Signal"].iat[i])
        # a new signal can come on the same candle that closed the previous one (as in the bot/backtest)
        if not sig or (open_until is not None and i < open_until):
            continue
        entry, atr = float(df["Close"].iat[i]), float(df["ATR"].iat[i])
        stop_d, tgt_d = cfg.SL_ATR * atr, cfg.TP_ATR * atr
        sl, tp = entry - sig * stop_d, entry + sig * tgt_d
        lots = lots_for(stop_d)
        res, exit_t, j = "OPEN", None, i + 1
        while j < len(df):
            hi, lo = float(df["High"].iat[j]), float(df["Low"].iat[j])
            hit_sl = lo <= sl if sig == 1 else hi >= sl
            hit_tp = hi >= tp if sig == 1 else lo <= tp
            if hit_sl or hit_tp:
                res, exit_t = ("SL" if hit_sl else "TP"), idx[j]
                break
            j += 1
        open_until = j
        r = -1.0 if res == "SL" else (cfg.TP_ATR / cfg.SL_ATR if res == "TP" else 0.0)
        pnl = (-stop_d if res == "SL" else tgt_d if res == "TP" else 0.0) * lots * cfg.CONTRACT_OZ
        out.append({"time": idx[i], "side": "BUY" if sig == 1 else "SELL", "entry": entry, "sl": sl, "tp": tp,
                    "stop_d": stop_d, "tgt_d": tgt_d, "lots": lots, "result": res, "exit": exit_t,
                    "r": r, "pnl": pnl})
    return out[-n:]


def spot_now() -> float | None:
    try:
        r = requests.get("https://api.gold-api.com/price/XAU", headers=HDR, timeout=15)
        r.raise_for_status()
        return float(r.json()["price"])
    except Exception:  # noqa: BLE001
        return None


def signal_state() -> dict:
    import json
    path = os.path.join("data", "signal_state.json")
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return {}


def news_line() -> str:
    """One line on the bot's news filter: blocked now, or the next event that will block it."""
    if not cfg.NEWS_FILTER:
        return '<span class="badge">News filter OFF</span>'
    import news
    events = news.load_events()
    if not events:
        return '<span class="badge bear">News calendar unavailable</span>'
    ev = news.blocked(events=events)
    if ev:
        until = ev["when"] + pd.Timedelta(minutes=cfg.NEWS_AFTER_MIN)
        return (f'<span class="badge bear">News block</span> {esc(ev["title"])}: no new trades until '
                f'{until:%H:%M} UTC.')
    nxt = news.next_event(events=events)
    if nxt:
        start = nxt["when"] - pd.Timedelta(minutes=cfg.NEWS_BEFORE_MIN)
        return (f'<span class="badge bull">News clear</span> Next block: {esc(nxt["title"])}, '
                f'from {start:%a %d %b %H:%M} UTC.')
    return '<span class="badge bull">News clear</span> No more high-impact USD events in the feed.'


def journal_summary() -> pd.DataFrame | None:
    """The signal bot's own log (signals.py / GitHub run): SIGNAL, SL and TP rows."""
    path = os.path.join("reports", "signals.csv")
    return pd.read_csv(path) if os.path.exists(path) else None


def setup_box(side: int, trigger: float, atr: float, allowed: bool, off: float) -> str:
    """Pending BUY/SELL plan if the breakout happens now: entry, SL, TP, lots, $ risk/reward."""
    stop_d, tgt_d = cfg.SL_ATR * atr, cfg.TP_ATR * atr
    entry = trigger + off
    sl, tp = entry - side * stop_d, entry + side * tgt_d
    lots = lots_for(stop_d)
    risk, reward = lots * stop_d * cfg.CONTRACT_OZ, lots * tgt_d * cfg.CONTRACT_OZ
    name, cls = ("BUY", "bull") if side == 1 else ("SELL", "bear")
    word = "closes above" if side == 1 else "closes below"
    state = (f'<span class="badge {cls}">ACTIVE</span>' if allowed
             else '<span class="badge">Blocked: trends disagree</span>')
    return f"""<div class="setup {cls if allowed else 'off'}">
      <div class=setuphead><b>{name} setup</b> {state}</div>
      <p class=muted>Triggers when an H1 candle {word} {entry:,.2f}</p>
      <table>
        <tr><th>Entry (approx.)</th><td>{entry:,.2f}</td></tr>
        <tr><th>Stop loss</th><td class=neg>{sl:,.2f} <span class=muted>({stop_d:,.2f} $)</span></td></tr>
        <tr><th>Take profit</th><td class=pos>{tp:,.2f} <span class=muted>({tgt_d:,.2f} $)</span></td></tr>
        <tr><th>Lot size</th><td>{lots:.2f}</td></tr>
        <tr><th>Risk / reward</th><td><span class=neg>-${risk:,.2f}</span> / <span class=pos>+${reward:,.2f}</span>
            <span class=muted>(1 : {cfg.TP_ATR / cfg.SL_ATR:.2f})</span></td></tr>
      </table></div>"""


# ---------------------------------------------------------------- html helpers
def esc(x) -> str:
    return html.escape(str(x))


def money(v: float) -> str:
    return f"{'+' if v >= 0 else '-'}${abs(v):,.2f}"


def spark(series: pd.Series, color_var: str, w=560, h=140, invert_note="") -> str:
    """Inline SVG line chart with min/max labels."""
    s = series.dropna()
    if len(s) < 2:
        return "<p class=muted>Not enough data.</p>"
    lo, hi = float(s.min()), float(s.max())
    span = (hi - lo) or 1
    pad = 6
    xs = [pad + i * (w - 2 * pad) / (len(s) - 1) for i in range(len(s))]
    ys = [pad + (h - 2 * pad) * (1 - (v - lo) / span) for v in s.values]
    pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in zip(xs, ys))
    return (f'<svg viewBox="0 0 {w} {h}" class=chart role=img aria-label="line chart">'
            f'<polyline points="{pts}" fill=none stroke="var({color_var})" stroke-width=2 '
            f'stroke-linejoin=round />'
            f'<circle cx="{xs[-1]:.1f}" cy="{ys[-1]:.1f}" r=3.5 fill="var({color_var})" /></svg>'
            f'<div class="axis"><span>{s.index[0]:%d %b %Y}</span>'
            f'<span>low {lo:,.2f} · high {hi:,.2f}</span><span>{s.index[-1]:%d %b %Y}</span></div>')


def change(s: pd.Series, days=20) -> tuple[float, float]:
    s = s.dropna()
    past = s[s.index <= s.index[-1] - pd.Timedelta(days=days)]
    base = past.iloc[-1] if len(past) else s.iloc[0]
    return float(s.iloc[-1]), float(s.iloc[-1] - base)


def arrow(v: float, good_when_up: bool | None = None) -> str:
    cls = "flat" if abs(v) < 1e-9 else ("up" if v > 0 else "down")
    if good_when_up is not None and abs(v) > 1e-9:
        cls += " good" if (v > 0) == good_when_up else " bad"
    return f'<span class="chg {cls}">{"▲" if v > 0 else "▼" if v < 0 else "■"} {abs(v):,.2f}</span>'


def trend_badge(v: int) -> str:
    return {1: '<span class="badge bull">UP</span>', -1: '<span class="badge bear">DOWN</span>'}.get(
        v, '<span class="badge">FLAT</span>')


def card(title: str, body: str, err: str | None = None, wide=False) -> str:
    inner = f"<p class=err>Could not load: {esc(err)}</p>" if err else body
    return f'<section class="card{" wide" if wide else ""}"><h2>{esc(title)}</h2>{inner}</section>'


# ---------------------------------------------------------------- page
def build() -> str:
    now = datetime.now(timezone.utc)
    gold, e_gold = safe(lambda: yahoo_daily("GC=F"))
    dxy, e_dxy = safe(lambda: yahoo_daily("DX-Y.NYB"))
    ry, e_ry = safe(lambda: fred("DFII10"))
    cot, e_cot = safe(cot_gold)
    cal, e_cal = safe(calendar)
    bot, e_bot = safe(bot_status)
    spot = spot_now()
    state = signal_state()
    jr = journal_summary()

    cards = []

    # --- Bot status
    if bot:
        sig_txt = {1: '<span class="badge bull">BUY signal</span>',
                   -1: '<span class="badge bear">SELL signal</span>'}.get(bot["signal"], '<span class="badge">No signal</span>')
        aligned = bot["h1"] == bot["daily"]
        body = f"""
        <div class=kpis>
          <div><div class=k>Last close (futures)</div><div class=v>{bot['close']:,.2f}</div></div>
          <div><div class=k>H1 trend</div><div class=v>{trend_badge(bot['h1'])}</div></div>
          <div><div class=k>Daily trend</div><div class=v>{trend_badge(bot['daily'])}</div></div>
          <div><div class=k>Now</div><div class=v>{sig_txt}</div></div>
        </div>
        <p>{'Trends agree: the bot can trade ' + ('buys' if bot['h1'] == 1 else 'sells') + ' on a breakout.' if aligned
            else 'Trends disagree: the bot stays out until they line up.'}</p>
        <p>{news_line()}</p>
        <table><tr><th>Buy breakout above (futures)</th><td>{bot['don_high']:,.2f}</td>
          <th>Sell breakout below (futures)</th><td>{bot['don_low']:,.2f}</td></tr>
          <tr><th>ATR (H1)</th><td>{bot['atr']:,.2f}</td><th>Stop / target</th>
          <td>{cfg.SL_ATR * bot['atr']:,.2f} / {cfg.TP_ATR * bot['atr']:,.2f}</td></tr></table>
        <p class=muted>Gold futures H1 data to {bot['time']:%d %b %Y %H:%M} UTC. Same rules as the signal bot.</p>"""
        cards.append(card("Bot status (strategy v2)", body))

        # --- Trade setups (both sides, spot prices)
        off = (spot - bot["close"]) if spot else 0.0
        h1, dly = bot["h1"], bot["daily"]
        price_note = (f"Spot XAUUSD now {spot:,.2f} (futures {bot['close']:,.2f}, offset {off:+.2f}). "
                      "Levels are in spot prices." if spot else
                      "Spot price unavailable: levels are in gold futures prices.")
        cards.append(card("Trade setups: entry, SL, TP", f"""
          <div class=setups>{setup_box(1, bot['don_high'], bot['atr'], h1 == 1 and dly == 1, off)}
          {setup_box(-1, bot['don_low'], bot['atr'], h1 == -1 and dly == -1, off)}</div>
          <p class=muted>{esc(price_note)} Lots = {cfg.RISK_PER_TRADE * 100:g}% risk of
          ${cfg.SIGNAL_EQUITY:,.0f} (SIGNAL_EQUITY in config.py). Stop = {cfg.SL_ATR:g}×ATR, target =
          {cfg.TP_ATR:g}×ATR. Levels move every hour with the breakout channel and ATR. Brokers quote a few
          dollars apart, so place SL/TP by the $ distances from your fill price. Entries only 07–20 UTC on weekdays,
          and not around high-impact USD news.</p>""", wide=True))

        # --- Open signal
        o = (state or {}).get("open")
        if o:
            px = spot or bot["close"]
            side_n = o.get("side_n", 1)
            to_sl, to_tp = abs(px - o["sl_spot"]), abs(o["tp_spot"] - px)
            run = (px - o["entry_spot"]) * side_n
            lots_o = o.get("lots") or lots_for(abs(o["entry_spot"] - o["sl_spot"]))
            body = f"""<div class=kpis>
              <div><div class=k>Side</div><div class=v><span class="badge {'bull' if side_n == 1 else 'bear'}">{esc(o['side'])}</span></div></div>
              <div><div class=k>Entry</div><div class=v>{o['entry_spot']:,.2f}</div></div>
              <div><div class=k>Stop loss</div><div class="v neg">{o['sl_spot']:,.2f}</div></div>
              <div><div class=k>Take profit</div><div class="v pos">{o['tp_spot']:,.2f}</div></div></div>
              <table><tr><th>Signal candle</th><td>{esc(o['candle'])} UTC</td><th>Lots</th><td>{lots_o:.2f}</td></tr>
              <tr><th>Price now</th><td>{px:,.2f}</td><th>Running</th>
                <td class="{'pos' if run >= 0 else 'neg'}">{run:+,.2f} $/oz ({money(run * lots_o * cfg.CONTRACT_OZ)})</td></tr>
              <tr><th>Distance to SL</th><td>{to_sl:,.2f}</td><th>Distance to TP</th><td>{to_tp:,.2f}</td></tr></table>"""
        else:
            body = ("<p>No open signal. The bot is waiting for the next breakout; "
                    "the setups above show where it would enter.</p>")
        cards.append(card("Open signal", body))

        # --- Signal history (replayed with the bot's rules)
        hist = bot["history"]
        closed = [h for h in hist if h["result"] != "OPEN"]
        wins = sum(h["result"] == "TP" for h in closed)
        net_r = sum(h["r"] for h in closed)
        net_usd = sum(h["pnl"] for h in closed)
        rows = ""
        for h in reversed(hist):
            res_badge = {"TP": "<span class='badge bull'>TP hit</span>",
                         "SL": "<span class='badge bear'>SL hit</span>"}.get(h["result"], "<span class=badge>Open</span>")
            side_cls = "bull" if h["side"] == "BUY" else "bear"
            pnl_cls = "pos" if h["pnl"] > 0 else "neg" if h["pnl"] < 0 else ""
            closed_at = f"{h['exit']:%d %b %H:%M}" if h["exit"] is not None else "-"
            rows += (f"<tr><td>{h['time']:%d %b %H:%M}</td>"
                     f"<td><span class='badge {side_cls}'>{h['side']}</span></td>"
                     f"<td>{h['entry']:,.2f}</td><td class=neg>{h['sl']:,.2f}</td><td class=pos>{h['tp']:,.2f}</td>"
                     f"<td>{h['lots']:.2f}</td><td>{res_badge}</td><td>{closed_at}</td>"
                     f"<td class='{pnl_cls}'>{h['r']:+.2f}R</td><td class='{pnl_cls}'>{money(h['pnl'])}</td></tr>")
        summary = (f"Last {len(closed)} closed: <b>{wins} TP</b>, <b>{len(closed) - wins} SL</b>, "
                   f"net <b class={'pos' if net_r >= 0 else 'neg'}>{net_r:+.2f}R ({money(net_usd)})</b>"
                   if closed else "No closed signals in the data yet.")
        cards.append(card("Recent signals with SL / TP results", f"""
          <p>{summary}</p>
          <div class=scroll><table class=list><tr><th>Signal (UTC)</th><th>Side</th><th>Entry</th><th>SL</th><th>TP</th>
          <th>Lots</th><th>Result</th><th>Closed (UTC)</th><th>R</th><th>P/L</th></tr>{rows}</table></div>
          <p class=muted>Replayed on gold futures prices with the bot's exact rules (one signal at a time, news filter on,
          SL counted first if both are hit in one candle). Lots and P/L use {cfg.RISK_PER_TRADE * 100:g}% of
          ${cfg.SIGNAL_EQUITY:,.0f} and ignore spread. Past results don't guarantee future ones.</p>""", wide=True))
    else:
        cards.append(card("Bot status (strategy v2)", "", e_bot))

    # --- Macro
    def macro(name, s, err, color, unit, good_when_up, note):
        if s is None:
            return card(name, "", err)
        last, d = change(s)
        return card(name, f'<div class=big>{last:,.2f}{unit} {arrow(d, good_when_up)}<span class=muted> 20 days</span></div>'
                          f'{spark(s, color)}<p class=muted>{note}</p>')
    cards.append(macro("Gold (COMEX futures)", gold, e_gold, "--gold", "", None, "Daily closes, last 12 months."))
    cards.append(macro("US Dollar Index (DXY)", dxy, e_dxy, "--blue", "", False,
                       "A rising dollar usually weighs on gold (colour shows the effect on gold)."))
    cards.append(macro("US 10Y real yield (TIPS)", ry, e_ry, "--purple", "%", False,
                       "FRED DFII10. Gold's main macro driver: higher real yields = higher cost of holding gold."))

    # --- Correlation
    if gold is not None and dxy is not None and ry is not None:
        rets = pd.concat({"gold": gold.pct_change(), "dxy": dxy.pct_change(), "ry": ry.diff()}, axis=1).dropna()
        last60 = rets.tail(60)
        c_dxy, c_ry = last60["gold"].corr(last60["dxy"]), last60["gold"].corr(last60["ry"])
        cards.append(card("What is driving gold now (60 days)", f"""
          <table><tr><th>Gold vs DXY correlation</th><td>{c_dxy:+.2f}</td></tr>
          <tr><th>Gold vs real yield correlation</th><td>{c_ry:+.2f}</td></tr></table>
          <p class=muted>Daily changes. Near -1 = the usual inverse link is strong; near 0 or positive = gold is
          trading on something else (central-bank buying, geopolitics, risk flows).</p>"""))

    # --- COT
    if cot is not None:
        last = cot.iloc[-1]
        prev = cot.iloc[-2] if len(cot) > 1 else last
        pct = (cot["net"].iloc[-1] - cot["net"].min()) / ((cot["net"].max() - cot["net"].min()) or 1) * 100
        cards.append(card("COT: hedge funds in gold", f"""
          <div class=big>{last['net']:,.0f} <span class=muted>net long contracts</span> {arrow(last['net'] - prev['net'])}</div>
          {spark(cot['net'], '--green')}
          <p>Positioning is at the <b>{pct:.0f}th percentile</b> of the last year.
          {'Very crowded long: rallies can stall and drops can be sharp.' if pct > 85 else
           'Light positioning: room for funds to buy.' if pct < 20 else 'Middle of the range.'}</p>
          <p class=muted>CFTC disaggregated report, managed money, week of {cot.index[-1]:%d %b %Y}.</p>"""))
    else:
        cards.append(card("COT: hedge funds in gold", "", e_cot))

    # --- Calendar
    if cal is not None:
        upcoming = cal[cal["when"] >= now - pd.Timedelta(hours=2)]
        shown, label = (upcoming, "") if len(upcoming) else (cal.tail(10), "<p class=muted>No upcoming events in the feed yet (it updates on weekends); showing the past week.</p>")
        rows = "".join(
            f"<tr><td>{r.when:%a %d %b %H:%M}</td><td>{esc(r.title)}</td><td>{esc(r.forecast or '-')}</td>"
            f"<td>{esc(r.previous or '-')}</td></tr>" for r in shown.itertuples())
        cards.append(card("High-impact USD news (UTC)", label +
                          f"<table class=list><tr><th>Time</th><th>Event</th><th>Forecast</th><th>Previous</th></tr>{rows}</table>"
                          "<p class=muted>Gold spreads widen and price can jump 10-30 $ on these. Consider staying flat.</p>",
                          wide=True))
    else:
        cards.append(card("High-impact USD news", "", e_cal, wide=True))

    # --- Calculator
    atr_now = bot["atr"] if bot else 10.0
    cards.append(card("Lot size calculator", f"""
      <div class=form>
        <label>Account equity ($)<input id=eq type=number value=10000 min=0 step=100></label>
        <label>Risk per trade (%)<input id=rk type=number value={cfg.RISK_PER_TRADE * 100:g} min=0 step=0.25></label>
        <label>Stop distance ($ per oz)<input id=sd type=number value={cfg.SL_ATR * atr_now:.2f} min=0 step=0.1></label>
        <label>Contract size (oz per lot)<input id=cs type=number value=100 min=1></label>
      </div>
      <div class=big id=lots></div>
      <p class=muted>Default stop = {cfg.SL_ATR:g} x current H1 ATR. Rounded down to 0.01 lot so you never exceed your risk.</p>"""))

    # --- Journal
    if jr is not None and len(jr):
        n_sig = int((jr["event"] == "SIGNAL").sum())
        n_tp, n_sl = int((jr["event"] == "TP").sum()), int((jr["event"] == "SL").sum())
        rows = ""
        for r in jr.tail(15).iloc[::-1].fillna("").itertuples():
            ev = str(r.event)
            cls = {"TP": "bull", "SL": "bear"}.get(ev, "")
            lv = (f"{float(r.entry_spot):,.2f} / {float(r.sl_spot):,.2f} / {float(r.tp_spot):,.2f}"
                  if ev == "SIGNAL" and str(r.entry_spot) else "")
            rows += (f"<tr><td>{esc(r.time_utc)}</td><td><span class='badge {cls}'>{esc(ev)}</span></td>"
                     f"<td>{esc(r.side)}</td><td>{lv}</td><td>{esc(r.lots)}</td></tr>")
        body = (f"<p>{n_sig} signals sent: {n_tp} hit TP, {n_sl} hit SL.</p>"
                "<div class=scroll><table class=list><tr><th>Time (UTC)</th><th>Event</th><th>Side</th>"
                f"<th>Entry / SL / TP</th><th>Lots</th></tr>{rows}</table></div>"
                "<p class=muted>From reports/signals.csv, the alerts your bot actually sent (spot prices).</p>")
    else:
        body = ("<p class=muted>No alerts sent yet. Every signal the bot sends you on Telegram, "
                "and every SL/TP hit, will be listed here.</p>")
    cards.append(card("Alerts log (sent by the bot)", body))

    online = bool(os.environ.get("GITHUB_ACTIONS"))
    return PAGE.format(updated=f"{now:%d %b %Y %H:%M} UTC", cards="\n".join(cards),
                       refresh="rebuilt automatically every hour on weekdays" if online
                       else "run <code>python dashboard.py</code> to refresh",
                       chart="chart.html")


PAGE = """<!DOCTYPE html>
<html lang=en><head><meta charset=utf-8><meta name=viewport content="width=device-width,initial-scale=1">
<title>Gold dashboard</title>
<style>
:root{{--bg:#f6f5f1;--card:#fff;--ink:#1c1b18;--muted:#6b685f;--line:#e4e1d8;
--gold:#b8860b;--blue:#2563eb;--purple:#7c3aed;--green:#15803d;--red:#b91c1c;--bullbg:#dcfce7;--bearbg:#fee2e2}}
@media (prefers-color-scheme:dark){{:root{{--bg:#14130f;--card:#1e1d19;--ink:#ece9e1;--muted:#a19d92;--line:#34322b;
--gold:#e0b341;--blue:#60a5fa;--purple:#a78bfa;--green:#4ade80;--red:#f87171;--bullbg:#14532d;--bearbg:#7f1d1d}}}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.5 system-ui,-apple-system,Segoe UI,sans-serif}}
header{{padding:24px 16px 8px;max-width:1200px;margin:auto}}
h1{{margin:0;font-size:26px}} h2{{margin:0 0 10px;font-size:16px}} h3{{font-size:14px;margin:14px 0 6px}}
main{{display:grid;grid-template-columns:repeat(auto-fit,minmax(340px,1fr));gap:14px;padding:12px 16px 32px;max-width:1200px;margin:auto}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:16px;min-width:0}}
.wide{{grid-column:1/-1}}
.muted{{color:var(--muted);font-size:13px}} .err{{color:var(--red)}}
.big{{font-size:24px;font-weight:650;margin-bottom:6px;font-variant-numeric:tabular-nums}}
.chart{{width:100%;height:auto;display:block}}
.axis{{display:flex;justify-content:space-between;color:var(--muted);font-size:12px;gap:8px;flex-wrap:wrap}}
.chg{{font-size:15px;font-weight:600}} .up{{color:var(--ink)}} .down{{color:var(--ink)}}
.good{{color:var(--green)}} .bad{{color:var(--red)}}
.kpis{{display:grid;grid-template-columns:repeat(4,1fr);gap:8px;margin-bottom:10px}}
.k{{color:var(--muted);font-size:12px}} .v{{font-size:17px;font-weight:650}}
.badge{{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:700;background:var(--line);white-space:nowrap}}
.bull{{background:var(--bullbg);color:var(--green)}} .bear{{background:var(--bearbg);color:var(--red)}}
table{{border-collapse:collapse;width:100%;font-size:14px;font-variant-numeric:tabular-nums}}
th,td{{text-align:left;padding:5px 6px;border-bottom:1px solid var(--line)}} th{{color:var(--muted);font-weight:500}}
.form{{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-bottom:10px}}
label{{font-size:13px;color:var(--muted);display:flex;flex-direction:column;gap:4px}}
input{{font:inherit;padding:7px 9px;border:1px solid var(--line);border-radius:8px;background:var(--bg);color:var(--ink)}}
.pos{{color:var(--green)}} .neg{{color:var(--red)}}
.setups{{display:grid;grid-template-columns:repeat(auto-fit,minmax(280px,1fr));gap:12px;margin-bottom:8px}}
.setup{{border:1px solid var(--line);border-radius:10px;padding:12px;border-left-width:4px}}
.setup.bull{{border-left-color:var(--green)}} .setup.bear{{border-left-color:var(--red)}}
.setup.off{{opacity:.6;border-left-color:var(--line)}}
.setup p{{margin:4px 0 8px}} .setuphead{{display:flex;justify-content:space-between;align-items:center;gap:8px}}
.scroll{{overflow-x:auto}}
@media (max-width:520px){{.kpis{{grid-template-columns:1fr 1fr}} main{{grid-template-columns:1fr}}}}
</style></head><body>
<header><h1>Gold (XAUUSD) dashboard</h1><p class=muted>Updated {updated} · {refresh} · <a href="{chart}">Live chart →</a> · not investment advice</p></header>
<main>
{cards}
</main>
<script>
function calc(){{
  const g=id=>parseFloat(document.getElementById(id).value)||0;
  const risk=g('eq')*g('rk')/100, perLot=g('sd')*g('cs');
  const lots=perLot>0?Math.floor(risk/perLot*100)/100:0;
  document.getElementById('lots').innerHTML=lots>0
    ? lots.toFixed(2)+' lots <span class=muted>risking $'+(lots*perLot).toFixed(2)+' of $'+risk.toFixed(2)+'</span>'
    : '<span class=muted>Risk too small for 0.01 lot at this stop.</span>';
}}
document.querySelectorAll('input').forEach(i=>i.addEventListener('input',calc));calc();
</script></body></html>"""


def main():
    os.makedirs("reports", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(build())
    print(f"Dashboard saved to {OUT}")


if __name__ == "__main__":
    main()
