"""Build the live gold chart page: reports/chart.html

    python chart.py          # then: python -m http.server 8765 --directory reports
                             # and open http://localhost:8765/chart.html

The page itself pulls live data in your browser (no keys, no MT5):
  * Candles: Binance PAXG/USDT (gold-backed token, tracks gold, trades 24/7), live via websocket
  * Spot XAUUSD price: gold-api.com, refreshed every 30 s
  * Chart: TradingView Lightweight Charts (open source, Apache-2.0)
It draws the bot's EMA 50/200, 20-bar breakout channel, BUY/SELL signals and news-block windows,
using the settings from config.py and the events from news.py baked in when you run this script.
"""
import json
import os
from datetime import datetime, timedelta, timezone

import pandas as pd

import config as cfg
import news

OUT = os.path.join("reports", "chart.html")


def collect_events() -> list[list]:
    now = pd.Timestamp.now(tz="UTC").tz_localize(None)
    events = {}
    for t, name in news.historical_events(now - pd.Timedelta(days=60), now + pd.Timedelta(days=45)):
        events[int(t.timestamp())] = name
    for e in news.load_events():
        events[int(e["when"].timestamp())] = e["title"]
    return sorted([[t, n] for t, n in events.items()])


def main():
    conf = {
        "emaFast": cfg.EMA_FAST, "emaSlow": cfg.EMA_SLOW, "donchian": cfg.DONCHIAN,
        "atrPeriod": cfg.ATR_PERIOD, "slAtr": cfg.SL_ATR, "tpAtr": cfg.TP_ATR,
        "dailyEma": cfg.DAILY_EMA, "sessionStart": cfg.SESSION_START_UTC, "sessionEnd": cfg.SESSION_END_UTC,
        "newsFilter": cfg.NEWS_FILTER, "newsBefore": cfg.NEWS_BEFORE_MIN, "newsAfter": cfg.NEWS_AFTER_MIN,
    }
    page = (PAGE.replace("__CFG__", json.dumps(conf))
                .replace("__EVENTS__", json.dumps(collect_events()))
                .replace("__BUILT__", datetime.now(timezone.utc).strftime("%d %b %Y %H:%M UTC"))
                .replace("__REFRESH__", "rebuilt automatically every hour" if os.environ.get("GITHUB_ACTIONS")
                         else "rerun <code>python chart.py</code> to refresh"))
    if not os.environ.get("GITHUB_ACTIONS"):   # locally the dashboard is dashboard.html, online it is index.html
        page = page.replace('href="index.html" id="dashlink"', 'href="dashboard.html" id="dashlink"')
    os.makedirs("reports", exist_ok=True)
    with open(OUT, "w", encoding="utf-8") as f:
        f.write(page)
    print(f"Chart saved to {OUT}")


PAGE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Gold live chart</title>
<script src="https://unpkg.com/lightweight-charts@4.2.0/dist/lightweight-charts.standalone.production.js"></script>
<style>
:root{--bg:#f6f5f1;--card:#fff;--ink:#1c1b18;--muted:#6b685f;--line:#e4e1d8;--grid:#eeebe3;
--gold:#b8860b;--blue:#2563eb;--purple:#7c3aed;--green:#15803d;--red:#b91c1c;--bullbg:#dcfce7;--bearbg:#fee2e2;--news:rgba(234,88,12,.13)}
@media (prefers-color-scheme:dark){:root{--bg:#14130f;--card:#1e1d19;--ink:#ece9e1;--muted:#a19d92;--line:#34322b;--grid:#26241f;
--gold:#e0b341;--blue:#60a5fa;--purple:#a78bfa;--green:#4ade80;--red:#f87171;--bullbg:#14532d;--bearbg:#7f1d1d;--news:rgba(251,146,60,.16)}}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font:14px/1.45 system-ui,-apple-system,Segoe UI,sans-serif}
.wrap{max-width:1400px;margin:auto;padding:16px}
header{display:flex;flex-wrap:wrap;align-items:baseline;gap:10px 18px;margin-bottom:12px}
h1{margin:0;font-size:22px}
.price{font-size:26px;font-weight:700;font-variant-numeric:tabular-nums}
.muted{color:var(--muted);font-size:12.5px}
.grid{display:grid;grid-template-columns:1fr 300px;gap:12px}
@media (max-width:900px){.grid{grid-template-columns:1fr}}
.card{background:var(--card);border:1px solid var(--line);border-radius:12px;padding:12px;min-width:0}
#chart{height:620px} @media (max-width:600px){#chart{height:440px}}
.legend{display:flex;flex-wrap:wrap;gap:6px 14px;font-size:12.5px;color:var(--muted);margin-top:8px}
.sw{display:inline-block;width:14px;height:3px;border-radius:2px;vertical-align:middle;margin-right:5px}
h2{font-size:14px;margin:0 0 8px}
table{width:100%;border-collapse:collapse;font-variant-numeric:tabular-nums}
td{padding:5px 2px;border-bottom:1px solid var(--line)} td:last-child{text-align:right;font-weight:600}
.badge{display:inline-block;padding:2px 8px;border-radius:999px;font-size:12px;font-weight:700;background:var(--line)}
.bull{background:var(--bullbg);color:var(--green)} .bear{background:var(--bearbg);color:var(--red)}
.status{margin:10px 0;padding:10px;border-radius:10px;background:var(--bg);font-weight:600}
.dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--muted);margin-right:6px}
.dot.live{background:var(--green)}
</style></head><body><div class="wrap">
<header>
  <h1>Gold live chart</h1>
  <a class="muted" href="index.html" id="dashlink">← Dashboard</a>
  <div><span class="muted">Spot XAUUSD</span> <span class="price" id="spot">…</span></div>
  <div><span class="muted">PAXG (chart)</span> <span class="price" id="paxg">…</span> <span class="muted" id="gap"></span></div>
  <div class="muted"><span class="dot" id="dot"></span><span id="conn">connecting…</span></div>
</header>
<div class="grid">
  <div class="card">
    <div id="chart"></div>
    <div class="legend">
      <span><span class="sw" style="background:var(--blue)"></span>EMA __F__</span>
      <span><span class="sw" style="background:var(--purple)"></span>EMA __S__</span>
      <span><span class="sw" style="background:var(--muted)"></span>20-bar breakout channel</span>
      <span><span class="sw" style="background:var(--gold)"></span>Spot XAUUSD</span>
      <span><span class="sw" style="background:var(--news);height:10px"></span>News block (no new trades)</span>
      <span>▲▼ bot signals (closed H1 candles, all filters applied)</span>
    </div>
  </div>
  <aside class="card">
    <h2>Bot view (strategy v2)</h2>
    <div class="status" id="status">Loading…</div>
    <table>
      <tr><td>H1 trend (EMA)</td><td id="h1">…</td></tr>
      <tr><td>Daily trend (EMA __D__)</td><td id="d1">…</td></tr>
      <tr><td>Session (07–20 UTC)</td><td id="sess">…</td></tr>
      <tr><td>News filter</td><td id="news">…</td></tr>
      <tr><td>Buy breakout above</td><td id="dh">…</td></tr>
      <tr><td>Sell breakout below</td><td id="dl">…</td></tr>
      <tr><td>ATR (H1)</td><td id="atr">…</td></tr>
      <tr><td>Stop / target distance</td><td id="sltp">…</td></tr>
    </table>
    <h2 style="margin-top:14px">Recent signals</h2>
    <table id="sigs"></table>
    <p class="muted" id="nextnews"></p>
    <p class="muted">Candles: Binance PAXG/USDT (tracks gold, trades weekends, so it differs a few $ from your broker).
      Spot: gold-api.com. Chart: TradingView Lightweight Charts (Apache-2.0). Settings and news built __BUILT__ (__REFRESH__). Not investment advice.</p>
  </aside>
</div></div>
<script>
const CFG = __CFG__;
const EVENTS = __EVENTS__;           // [utcSeconds, title]
const H = 3600, DAY = 86400;
const css = n => getComputedStyle(document.documentElement).getPropertyValue(n).trim();
const $ = id => document.getElementById(id);
const fmt = v => v == null || isNaN(v) ? '—' : v.toLocaleString('en-US', {minimumFractionDigits: 2, maximumFractionDigits: 2});
const badge = v => v > 0 ? '<span class="badge bull">UP</span>' : v < 0 ? '<span class="badge bear">DOWN</span>' : '<span class="badge">FLAT</span>';
const utc = t => new Date(t * 1000).toISOString().slice(5, 16).replace('T', ' ');

// ---------------- chart
const chart = LightweightCharts.createChart($('chart'), {
  autoSize: true,
  layout: {background: {color: css('--card')}, textColor: css('--muted')},
  grid: {vertLines: {color: css('--grid')}, horzLines: {color: css('--grid')}},
  rightPriceScale: {borderColor: css('--line')}, timeScale: {borderColor: css('--line'), timeVisible: true, rightOffset: 6},
  crosshair: {mode: 0},
});
const newsSeries = chart.addHistogramSeries({priceScaleId: 'news', color: css('--news'), priceLineVisible: false, lastValueVisible: false});
chart.priceScale('news').applyOptions({scaleMargins: {top: 0, bottom: 0}, visible: false});
const candles = chart.addCandlestickSeries({upColor: css('--green'), downColor: css('--red'), borderVisible: false,
  wickUpColor: css('--green'), wickDownColor: css('--red')});
const line = (c, w = 2, style = 0) => chart.addLineSeries({color: c, lineWidth: w, lineStyle: style, priceLineVisible: false, lastValueVisible: false, crosshairMarkerVisible: false});
const emaF = line(css('--blue')), emaS = line(css('--purple'));
const donH = line(css('--muted'), 1, 2), donL = line(css('--muted'), 1, 2);
let spotLine = null;

// ---------------- indicators (same maths as strategy.py)
function ema(v, n) { const k = 2 / (n + 1); let p; return v.map((x, i) => (p = i ? x * k + p * (1 - k) : x)); }
function atr(b, n) {
  let p; return b.map((x, i) => {
    const tr = i ? Math.max(x.high - x.low, Math.abs(x.high - b[i-1].close), Math.abs(x.low - b[i-1].close)) : x.high - x.low;
    return (p = i ? p + (tr - p) / n : tr);
  });
}
function newsBlockedAt(entry) {
  if (!CFG.newsFilter) return null;
  for (const [t, title] of EVENTS) if (entry >= t - CFG.newsBefore * 60 && entry <= t + CFG.newsAfter * 60) return {t, title};
  return null;
}

let bars = [], daily = [];
async function getKlines(interval, limit) {
  const r = await fetch(`https://api.binance.com/api/v3/klines?symbol=PAXGUSDT&interval=${interval}&limit=${limit}`);
  if (!r.ok) throw new Error('Binance HTTP ' + r.status);
  return (await r.json()).map(k => ({time: k[0] / 1000, open: +k[1], high: +k[2], low: +k[3], close: +k[4]}));
}

function compute() {
  const closes = bars.map(b => b.close);
  const f = ema(closes, CFG.emaFast), s = ema(closes, CFG.emaSlow), a = atr(bars, CFG.atrPeriod);
  // daily trend: sign(daily close - daily EMA) of the PREVIOUS completed day
  const dEma = ema(daily.map(d => d.close), CFG.dailyEma);
  const dTrend = {}; daily.forEach((d, i) => dTrend[d.time + DAY] = Math.sign(d.close - dEma[i]));
  const n = CFG.donchian, out = [];
  for (let i = 0; i < bars.length; i++) {
    const b = bars[i];
    let hi = NaN, lo = NaN;
    if (i >= n) { hi = -Infinity; lo = Infinity; for (let j = i - n; j < i; j++) { hi = Math.max(hi, bars[j].high); lo = Math.min(lo, bars[j].low); } }
    const dayStart = Math.floor(b.time / DAY) * DAY;
    const dt = CFG.dailyEma ? (dTrend[dayStart] ?? 0) : 0;
    const d = new Date(b.time * 1000), hour = d.getUTCHours(), wd = d.getUTCDay();
    // Spot gold is closed Sat/Sun (PAXG is not): never signal on weekend candles.
    const inSess = wd !== 0 && wd !== 6 && hour >= CFG.sessionStart && hour < CFG.sessionEnd;
    const up = f[i] > s[i] && (!CFG.dailyEma || dt > 0), down = f[i] < s[i] && (!CFG.dailyEma || dt < 0);
    const blk = newsBlockedAt(b.time + H);
    const closed = i < bars.length - 1;
    let sig = 0;
    if (closed && i >= CFG.emaSlow && inSess && !blk) sig = up && b.close > hi ? 1 : down && b.close < lo ? -1 : 0;
    out.push({b, f: f[i], s: s[i], a: a[i], hi, lo, dt, h1: f[i] > s[i] ? 1 : -1, inSess, blk, sig});
  }
  return out;
}

function render() {
  if (!bars.length) return;
  const r = compute();
  candles.setData(bars);
  emaF.setData(r.map(x => ({time: x.b.time, value: x.f})));
  emaS.setData(r.map(x => ({time: x.b.time, value: x.s})).slice(CFG.emaSlow));
  donH.setData(r.filter(x => !isNaN(x.hi)).map(x => ({time: x.b.time, value: x.hi})));
  donL.setData(r.filter(x => !isNaN(x.lo)).map(x => ({time: x.b.time, value: x.lo})));
  newsSeries.setData(r.map(x => ({time: x.b.time, value: x.blk ? 1 : 0})));
  const sigs = r.filter(x => x.sig);
  candles.setMarkers(sigs.map(x => x.sig > 0
    ? {time: x.b.time, position: 'belowBar', color: css('--green'), shape: 'arrowUp', text: 'BUY'}
    : {time: x.b.time, position: 'aboveBar', color: css('--red'), shape: 'arrowDown', text: 'SELL'}));

  const last = r[r.length - 1], prev = r[r.length - 2];   // last = forming candle, prev = last closed
  $('paxg').textContent = fmt(last.b.close);
  $('h1').innerHTML = badge(prev.h1);
  $('d1').innerHTML = CFG.dailyEma ? badge(last.dt) : 'off';
  $('sess').innerHTML = last.inSess ? '<span class="badge bull">OPEN</span>' : '<span class="badge">CLOSED</span>';
  const nowBlk = newsBlockedAt(Date.now() / 1000);
  $('news').innerHTML = !CFG.newsFilter ? 'off' : nowBlk ? `<span class="badge bear">BLOCK</span>` : '<span class="badge bull">CLEAR</span>';
  $('dh').textContent = fmt(last.hi); $('dl').textContent = fmt(last.lo); $('atr').textContent = fmt(prev.a);
  $('sltp').textContent = `${fmt(CFG.slAtr * prev.a)} / ${fmt(CFG.tpAtr * prev.a)}`;

  const aligned = prev.h1 === last.dt || !CFG.dailyEma;
  let st;
  if (prev.sig) st = `${prev.sig > 0 ? '▲ BUY' : '▼ SELL'} signal on the last closed candle (${utc(prev.b.time)} UTC)`;
  else if (nowBlk) st = `News block: ${nowBlk.title}. No new trades.`;
  else if (!aligned) st = 'Waiting: H1 and daily trends disagree.';
  else if (!last.inSess) st = `Trends ${prev.h1 > 0 ? 'up' : 'down'}; waiting for the London/NY session.`;
  else st = prev.h1 > 0 ? `Trends up: watching for a close above ${fmt(last.hi)}.` : `Trends down: watching for a close below ${fmt(last.lo)}.`;
  $('status').textContent = st;

  $('sigs').innerHTML = sigs.slice(-8).reverse().map(x =>
    `<tr><td>${utc(x.b.time)}</td><td>${x.sig > 0 ? '<span class="badge bull">BUY</span>' : '<span class="badge bear">SELL</span>'} ${fmt(x.b.close)}</td></tr>`
  ).join('') || '<tr><td class="muted">No signals in view</td><td></td></tr>';

  const nowS = Date.now() / 1000;
  const nx = EVENTS.find(([t]) => t + CFG.newsAfter * 60 >= nowS);
  $('nextnews').textContent = nx ? `Next news block: ${nx[1]}, ${utc(nx[0] - CFG.newsBefore * 60)} UTC.` : 'No upcoming news events baked in.';
  updateGap();
}

// ---------------- spot price
let spot = null;
async function loadSpot() {
  try {
    const j = await (await fetch('https://api.gold-api.com/price/XAU')).json();
    spot = +j.price; $('spot').textContent = fmt(spot);
    if (spotLine) candles.removePriceLine(spotLine);
    spotLine = candles.createPriceLine({price: spot, color: css('--gold'), lineWidth: 1, lineStyle: 2, axisLabelVisible: true, title: 'Spot'});
    updateGap();
  } catch (e) { $('spot').textContent = 'n/a'; }
}
function updateGap() {
  if (spot == null || !bars.length) return;
  const g = bars[bars.length - 1].close - spot;
  $('gap').textContent = `(${g >= 0 ? '+' : ''}${fmt(g)} vs spot)`;
}

// ---------------- live updates
let pending = false;
function schedule() { if (!pending) { pending = true; setTimeout(() => { pending = false; render(); }, 500); } }
function connect() {
  const ws = new WebSocket('wss://stream.binance.com:9443/ws/paxgusdt@kline_1h');
  ws.onopen = () => { $('dot').className = 'dot live'; $('conn').textContent = 'live'; };
  ws.onclose = () => { $('dot').className = 'dot'; $('conn').textContent = 'reconnecting…'; setTimeout(connect, 3000); };
  ws.onmessage = ev => {
    const k = JSON.parse(ev.data).k;
    const bar = {time: k.t / 1000, open: +k.o, high: +k.h, low: +k.l, close: +k.c};
    const last = bars[bars.length - 1];
    if (last && last.time === bar.time) bars[bars.length - 1] = bar;
    else if (!last || bar.time > last.time) { bars.push(bar); if (bars.length > 1500) bars.shift(); }
    candles.update(bar);
    $('paxg').textContent = fmt(bar.close); updateGap();
    if (k.x) schedule();          // full recompute when a candle closes
  };
}

(async () => {
  try {
    [bars, daily] = await Promise.all([getKlines('1h', 1000), getKlines('1d', 200)]);
    render();
    chart.timeScale().setVisibleLogicalRange({from: bars.length - 240, to: bars.length + 6});
    connect();
  } catch (e) { $('status').textContent = 'Could not load candles: ' + e.message; }
  loadSpot(); setInterval(loadSpot, 30000);
  setInterval(render, 60000);       // keep news/session state fresh
})();
</script></body></html>"""

PAGE = (PAGE.replace("__F__", str(cfg.EMA_FAST)).replace("__S__", str(cfg.EMA_SLOW))
            .replace("__D__", str(cfg.DAILY_EMA)))

if __name__ == "__main__":
    main()
