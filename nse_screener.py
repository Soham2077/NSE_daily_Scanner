import csv
import datetime
import html
import json
import os
import re
import statistics
import time
import urllib.parse
import urllib.request

# ================= CONFIG (Tweak thresholds here) =================
MIN_MCAP_CR           = 5_000    # ₹5,000 Cr+ (Small, Mid & Large Cap)
SMALL_CAP_MAX_CR      = 10_000   # Stocks from ₹5,000 Cr to ₹10,000 Cr tagged as Small Cap
MIN_ROCE              = 15.0     # %
MIN_ROE               = 15.0     # %
MIN_CFO_EBITDA        = 70.0     # %
MAX_DEBT_EQ           = 0.5      # Ratio (0.5 = 50%)
DIST_52W_MIN          = -5.0     # % from 52-week high
DIST_52W_MAX          = 5.0      # % from 52-week high
DIST_50DMA_MIN        = 0.0      # % above 50-DMA
DIST_50DMA_MAX        = 10.0     # % above 50-DMA
RSI_DAILY_MIN         = 50.0
RSI_DAILY_MAX         = 68.0
RSI_WEEKLY_MAX        = 75.0
MIN_VOL_MULT          = 1.5      # Priority 1: Breakout volume target (1.5x+)
FALLBACK_VOL_MULT     = 1.0      # Priority 2: Coiled volume watchlist (1.0x to 1.49x)
WATCHLIST_VOL_MULT    = 0.0      # Priority 3: Low-volume fallback at 3:35 PM only

# Market regime & India VIX thresholds
VIX_CAUTION_LEVEL     = 18.0     # VIX >= 18 triggers CAUTION
VIX_DEFENSIVE_LEVEL   = 22.0     # VIX > 22 triggers DEFENSIVE

# Upcoming earnings gap-risk warning (warning tag only; never rejects stocks)
EARNINGS_WARN_DAYS    = 7        # Flag stocks with scheduled results within 0–7 days

# Intraday volume pace projection (applies only during intraday market hours)
USE_INTRADAY_VOL_PACE = True     # Project full-day volume using NSE U-shaped curve
VOL_PACE_START_MIN    = 30       # Start projecting 30 mins after open (9:45 AM IST)

# Breakout candle quality rules (applies to P1 & P2 volume alerts)
REQUIRE_GREEN_CANDLE  = True     # Require Close > Open (blocks high-vol red traps)
MIN_CANDLE_RANGE_POS  = 0.70     # Must trade/close in top 30% of daily High-Low range

# Quarterly profit consistency rules
Q_MAX_DROP_PCT        = 20.0     # Max allowed drop below adjusted annual quarterly avg (-20%)
Q_OUTLIER_ABOVE_PCT   = 40.0     # Exclude quarters > +40% above raw annual quarterly avg

# Mainboard IPO GMP rule (3:35 PM final run only)
MIN_IPO_GMP_PCT       = 15.0     # Only alert Mainboard IPOs strictly above 15% GMP
STATE_FILE            = "daily_state.json"
# ==================================================================

IST = datetime.timezone(datetime.timedelta(hours=5, minutes=30))
HEADERS = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36"}

# Cumulative NSE cash-market intraday volume curve: (minutes since 09:15 IST, expected fraction)
NSE_VOL_CURVE = [
    (0,   0.00),   # 09:15 IST
    (15,  0.11),   # 09:30 IST
    (30,  0.19),   # 09:45 IST
    (60,  0.30),   # 10:15 IST
    (120, 0.45),   # 11:15 IST
    (180, 0.56),   # 12:15 IST
    (240, 0.66),   # 13:15 IST
    (300, 0.78),   # 14:15 IST
    (345, 0.90),   # 15:00 IST
    (375, 1.00),   # 15:30 IST
]

FIELDS = [
    "name", "sector", "close", "volume", "market_cap_basic",
    "EMA20", "SMA50", "SMA200", "RSI", "RSI|1W",
    "price_52_week_high", "Perf.3M",
    "net_income_fy", "net_income_ttm",
    "return_on_equity", "debt_to_equity_fq",
    "ebit_ttm", "ebitda_ttm",
    "cash_f_operating_activities_ttm", "cash_f_operating_activities_fy",
    "total_assets_fq", "total_current_liabilities_fq",
    "earnings_release_next_date",
]

INVESTING_QUOTES = [
    ("The stock market is a device for transferring money from the impatient to the patient.", "Warren Buffett"),
    ("The big money is not in the buying and selling, but in the waiting.", "Charlie Munger"),
    ("In the short run, the market is a voting machine, but in the long run, it is a weighing machine.", "Benjamin Graham"),
    ("Know what you own, and know why you own it.", "Peter Lynch"),
    ("Respect the market. Have an open mind. Know what to stake. Know when to take a loss.", "Rakesh Jhunjhunwala"),
    ("Risk comes from not knowing what you're doing.", "Warren Buffett"),
    ("The four most dangerous words in investing are: 'This time it's different.'", "Sir John Templeton"),
    ("Rule No. 1: Never lose money. Rule No. 2: Never forget Rule No. 1.", "Warren Buffett"),
    ("Cut your losses short and let your winners run.", "Jesse Livermore"),
    ("What seems too high and risky to the majority generally goes higher, and what seems low and cheap generally goes lower.", "William O'Neil"),
    ("Good investing is not necessarily about making good decisions. It's about consistently not screwing up.", "Morgan Housel"),
    ("It's not whether you're right or wrong that's important, but how much money you make when you're right and how much you lose when you're wrong.", "George Soros"),
    ("Successful investing is about managing risk, not avoiding it.", "Benjamin Graham"),
    ("Superior investors know that high quality doesn't guarantee a good investment; price paid matters.", "Howard Marks"),
    ("Price is what you pay. Value is what you get.", "Warren Buffett"),
    ("The trend is your friend until the end when it bends.", "Ed Seykota"),
    ("Amateurs want to be right. Professionals want to make money.", "Mark Minervini"),
    ("Markets can remain irrational longer than you can remain solvent.", "John Maynard Keynes"),
    ("Compound interest is the eighth wonder of the world. He who understands it, earns it; he who doesn't, pays it.", "Albert Einstein"),
    ("Never invest in a business you cannot understand.", "Warren Buffett"),
    ("Far more money has been lost by investors trying to anticipate corrections than lost in the corrections themselves.", "Peter Lynch"),
    ("Invert, always invert.", "Charlie Munger"),
    ("Wait for the right pitch. In investing, there are no called strikes.", "Warren Buffett"),
    ("Discipline is the bridge between goals and accomplishment in the markets.", "Mark Minervini"),
    ("You get recessions, you have stock market declines. If you don't understand that's going to happen, you're not ready for the markets.", "Peter Lynch"),
    ("An investment in knowledge pays the best interest.", "Benjamin Franklin"),
    ("The essence of investment management is the management of risks, not the management of returns.", "Benjamin Graham"),
    ("Bull markets are born on pessimism, grow on skepticism, mature on optimism, and die on euphoria.", "Sir John Templeton"),
    ("Don't look for the needle in the haystack. Just buy the haystack—or only the sharpest leaders.", "John Bogle"),
    ("Focus on the downside, and the upside will take care of itself.", "Howard Marks"),
]


def is_num(*values):
    return all(isinstance(v, (int, float)) for v in values)


def now_ist():
    return datetime.datetime.now(IST)


def calc_ema(values, period):
    if len(values) < period:
        return None
    k = 2.0 / (period + 1)
    ema = sum(values[:period]) / period
    for v in values[period:]:
        ema = (v * k) + (ema * (1.0 - k))
    return ema


def get_earnings_warning(earnings_ts, dt_ist):
    """
    Returns a warning string if scheduled next earnings are within 0..EARNINGS_WARN_DAYS days,
    otherwise returns an empty string (never rejects stocks with missing dates).
    """
    if not is_num(earnings_ts) or earnings_ts <= 0:
        return ""
    try:
        ts = float(earnings_ts)
        if ts > 1e12:  # Handle millisecond timestamps defensively
            ts /= 1000.0
        earn_date = datetime.datetime.fromtimestamp(ts, IST).date()
        days_away = (earn_date - dt_ist.date()).days
        if 0 <= days_away <= EARNINGS_WARN_DAYS:
            date_str = earn_date.strftime("%d %b").lstrip("0")
            if days_away == 0:
                return f"Earnings TODAY ({date_str})"
            return f"Earnings in {days_away}d ({date_str})"
    except Exception:
        pass
    return ""


def get_nse_cum_vol_fraction(mins_elapsed):
    """Returns expected cumulative full-day volume fraction at mins_elapsed since 09:15 IST."""
    if mins_elapsed <= 0:
        return 0.0
    if mins_elapsed >= 375:
        return 1.0
    for (t0, f0), (t1, f1) in zip(NSE_VOL_CURVE, NSE_VOL_CURVE[1:]):
        if t0 <= mins_elapsed <= t1:
            ratio = (mins_elapsed - t0) / (t1 - t0)
            return f0 + ratio * (f1 - f0)
    return 1.0


def compute_volume_metrics(raw_vol_ratio, mode, dt_ist, last_bar_date, quote_dt_ist):
    """
    During intraday market hours (after 9:45 AM IST) on an active trading day,
    projects full-day volume ratio using the U-shaped NSE volume curve.
    Returns (effective_vol_ratio, pace_vol_ratio_or_None).
    """
    if mode != "intraday" or not USE_INTRADAY_VOL_PACE:
        return raw_vol_ratio, None

    today_str = dt_ist.strftime("%Y-%m-%d")
    if last_bar_date != today_str:
        # Avoid inflating yesterday's full-day volume on holidays or pre-open bars
        return raw_vol_ratio, None

    now_mins = (dt_ist.hour * 60 + dt_ist.minute) - (9 * 60 + 15)
    eff_mins = now_mins

    # If Yahoo's quote timestamp is from today's live session, honor its actual lag
    if quote_dt_ist and quote_dt_ist.strftime("%Y-%m-%d") == today_str:
        quote_mins = (quote_dt_ist.hour * 60 + quote_dt_ist.minute) - (9 * 60 + 15)
        if 0 <= quote_mins <= 375:
            eff_mins = min(now_mins, quote_mins)

    if eff_mins < VOL_PACE_START_MIN or eff_mins >= 375:
        return raw_vol_ratio, None

    expected_frac = get_nse_cum_vol_fraction(eff_mins)
    if expected_frac <= 0 or expected_frac >= 1.0:
        return raw_vol_ratio, None

    pace_ratio = raw_vol_ratio / expected_frac
    return pace_ratio, pace_ratio


def load_daily_state(today_str):
    if os.path.exists(STATE_FILE):
        try:
            with open(STATE_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if data.get("date") == today_str and isinstance(data.get("alerted"), dict):
                return data
        except Exception:
            pass
    return {"date": today_str, "alerted": {}}


def save_daily_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def send_telegram(html_message):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram credentials not set; printing message locally:\n", html_message)
        return

    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    lines = html_message.split("\n")
    chunks, current = [], ""

    for line in lines:
        if len(current) + len(line) + 1 > 3800:
            chunks.append(current)
            current = line
        else:
            current = f"{current}\n{line}" if current else line
    if current:
        chunks.append(current)

    for chunk in chunks:
        payload = urllib.parse.urlencode({
            "chat_id": chat_id,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }).encode("utf-8")
        req = urllib.request.Request(api_url, data=payload, method="POST")
        with urllib.request.urlopen(req, timeout=15) as resp:
            if resp.status != 200:
                print(f"Telegram API warning: HTTP {resp.status}")
        time.sleep(0.3)
    print("Sent notification to Telegram!")


def fetch_tv_universe():
    url = "https://scanner.tradingview.com/india/scan"
    payload = {
        "filter": [
            {"left": "market_cap_basic", "operation": "greater", "right": MIN_MCAP_CR * 1e7},
            {"left": "type", "operation": "equal", "right": "stock"},
        ],
        "options": {"lang": "en"},
        "markets": ["india"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": FIELDS,
        "sort": {"sortBy": "market_cap_basic", "sortOrder": "desc"},
        "range": [0, 2500],
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={**HEADERS, "Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=20) as resp:
        raw = json.loads(resp.read().decode("utf-8"))

    rows = []
    for item in raw.get("data", []):
        if item.get("s", "").startswith("NSE:"):
            rows.append(dict(zip(FIELDS, item.get("d", []))))
    return rows


def fetch_market_regime():
    """
    Fetches Nifty 50 (3M return, close, 20-EMA, 50-DMA) and India VIX in one
    TradingView call, with Yahoo Finance (^NSEI / ^INDIAVIX) fallback.
    Classifies the market into RISK-ON, CAUTION, or DEFENSIVE.
    """
    nifty_close = nifty_ema20 = nifty_sma50 = nifty_3m = vix = None

    # Primary: single TradingView request for both Nifty 50 and India VIX
    try:
        url = "https://scanner.tradingview.com/india/scan"
        payload = {
            "symbols": {"tickers": ["NSE:NIFTY", "NSE:INDIAVIX"]},
            "columns": ["close", "EMA20", "SMA50", "Perf.3M"],
        }
        req = urllib.request.Request(
            url,
            data=json.dumps(payload).encode("utf-8"),
            headers={**HEADERS, "Content-Type": "application/json"},
            method="POST",
        )
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = json.loads(resp.read().decode("utf-8"))

        for item in raw.get("data", []):
            sym = item.get("s", "")
            vals = item.get("d", [])
            if sym == "NSE:NIFTY" and len(vals) >= 4:
                nifty_close = float(vals[0]) if is_num(vals[0]) else None
                nifty_ema20 = float(vals[1]) if is_num(vals[1]) else None
                nifty_sma50 = float(vals[2]) if is_num(vals[2]) else None
                nifty_3m = float(vals[3]) if is_num(vals[3]) else None
            elif sym == "NSE:INDIAVIX" and len(vals) >= 1:
                vix = float(vals[0]) if is_num(vals[0]) else None
    except Exception as e:
        print(f"TradingView market regime fetch skipped: {e}")

    # Fallback 1: Yahoo Finance ^NSEI if any Nifty metric is missing
    if not is_num(nifty_3m, nifty_close, nifty_ema20, nifty_sma50):
        try:
            encoded = urllib.parse.quote("^NSEI")
            yh_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=4mo&interval=1d"
            req = urllib.request.Request(yh_url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            res = data["chart"]["result"][0]
            ts = res["timestamp"]
            closes_raw = res["indicators"]["quote"][0]["close"]
            pairs = [(t, c) for t, c in zip(ts, closes_raw) if is_num(t, c)]
            closes = [c for _, c in pairs]

            if closes:
                if nifty_close is None:
                    nifty_close = float(closes[-1])
                if nifty_ema20 is None:
                    nifty_ema20 = calc_ema(closes, 20)
                if nifty_sma50 is None and len(closes) >= 50:
                    nifty_sma50 = sum(closes[-50:]) / 50.0
                if nifty_3m is None:
                    target_ts = pairs[-1][0] - (90 * 86400)
                    past_close = min(pairs, key=lambda p: abs(p[0] - target_ts))[1]
                    nifty_3m = ((pairs[-1][1] / past_close) - 1) * 100.0
        except Exception as e:
            print(f"Yahoo ^NSEI fallback failed: {e}")

    if nifty_3m is None:
        raise RuntimeError("Unable to fetch Nifty 50 3M return from TradingView or Yahoo Finance.")

    # Fallback 2: Yahoo Finance ^INDIAVIX if VIX is missing
    if vix is None:
        try:
            encoded = urllib.parse.quote("^INDIAVIX")
            vix_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=5d&interval=1d"
            req = urllib.request.Request(vix_url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            res = data["chart"]["result"][0]
            vix_closes = [c for c in res["indicators"]["quote"][0].get("close", []) if is_num(c)]
            if vix_closes:
                vix = float(vix_closes[-1])
            elif is_num(res.get("meta", {}).get("regularMarketPrice")):
                vix = float(res["meta"]["regularMarketPrice"])
        except Exception as e:
            print(f"Yahoo ^INDIAVIX fallback skipped: {e}")

    above_20 = (nifty_close > nifty_ema20) if is_num(nifty_close, nifty_ema20) else None
    above_50 = (nifty_close > nifty_sma50) if is_num(nifty_close, nifty_sma50) else None

    if above_20 is True and above_50 is True:
        trend_text = "Nifty > 20EMA & 50DMA"
    elif above_20 is False and above_50 is True:
        trend_text = "Nifty < 20EMA (above 50DMA)"
    elif above_20 is True and above_50 is False:
        trend_text = "Nifty > 20EMA (below 50DMA)"
    elif above_20 is False and above_50 is False:
        trend_text = "Nifty < 20EMA & 50DMA"
    else:
        trend_text = "Nifty trend N/A"

    vix_text = f"VIX: {vix:.1f}" if is_num(vix) else "VIX: N/A"

    if (above_50 is False) or (is_num(vix) and vix > VIX_DEFENSIVE_LEVEL):
        regime_label = "🔴 DEFENSIVE"
    elif (above_20 is False) or (is_num(vix) and vix >= VIX_CAUTION_LEVEL):
        regime_label = "🟡 CAUTION"
    elif above_20 is True and above_50 is True:
        regime_label = "🟢 RISK-ON"
    else:
        regime_label = "⚪ NEUTRAL"

    regime_html = (
        f"Regime: <b>{html.escape(regime_label)}</b> | "
        f"{html.escape(trend_text)} | {html.escape(vix_text)}"
    )
    regime_plain = f"{regime_label} | {trend_text} | {vix_text}"

    return {
        "nifty_3m": nifty_3m,
        "vix": vix,
        "label": regime_label,
        "html_line": regime_html,
        "plain": regime_plain,
    }


def fetch_yahoo_history(symbol, range_str="2mo"):
    encoded = urllib.parse.quote(symbol)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range={range_str}&interval=1d"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    res = data["chart"]["result"][0]
    meta = res.get("meta", {})
    timestamps = res.get("timestamp", [])
    quote = res["indicators"]["quote"][0]

    opens = quote.get("open", [])
    highs = quote.get("high", [])
    lows = quote.get("low", [])
    closes = quote.get("close", [])
    raw_vols = quote.get("volume", [])

    vol_pairs = [(t, v) for t, v in zip(timestamps, raw_vols) if is_num(t, v)]
    volumes = [v for _, v in vol_pairs]
    last_bar_date = (
        datetime.datetime.fromtimestamp(vol_pairs[-1][0], IST).strftime("%Y-%m-%d")
        if vol_pairs
        else None
    )

    rmt = meta.get("regularMarketTime")
    quote_dt_ist = datetime.datetime.fromtimestamp(rmt, IST) if is_num(rmt) else None

    valid_candles = [
        (o, h, l, c)
        for o, h, l, c in zip(opens, highs, lows, closes)
        if is_num(o, h, l, c)
    ]
    latest_candle = valid_candles[-1] if valid_candles else None
    prev_close = valid_candles[-2][3] if len(valid_candles) >= 2 else None
    return volumes, latest_candle, prev_close, last_bar_date, quote_dt_ist


def check_breakout_candle_quality(latest_candle, prev_close=None):
    """
    Verifies buyer control on breakout/coiled volume days:
    1. Green candle: Close > Open (or flat upper-circuit lock above previous close).
    2. Upper-wick filter: Close sits in the top 30% of the daily High-Low range (>= 0.70).
    Returns (passed: bool, range_pos_pct: int, reason: str).
    """
    if not latest_candle:
        return False, 0, "missing OHLC data"

    o, h, l, c = latest_candle
    span = h - l

    if span <= 0:
        # Handles upper-circuit lock where Open == High == Low == Close > previous close
        if prev_close is not None and c > prev_close:
            return True, 100, "upper-circuit lock"
        return False, 0, "flat/zero-range candle"

    range_pos = (c - l) / span
    range_pos_pct = int(round(range_pos * 100))

    if REQUIRE_GREEN_CANDLE and c <= o:
        return False, range_pos_pct, f"red/doji candle (C={c:.2f} <= O={o:.2f})"

    if range_pos < MIN_CANDLE_RANGE_POS:
        return (
            False,
            range_pos_pct,
            f"long upper wick (pos={range_pos_pct}% < {int(MIN_CANDLE_RANGE_POS * 100)}%)",
        )

    return True, range_pos_pct, "ok"


def check_quarterly_profit_consistency(symbol):
    """
    Rules:
    1. Fetch last 4 quarters of Net Income from Yahoo Finance fundamentals-timeseries.
    2. Reject immediately if ANY single quarter is <= 0 (loss or zero).
    3. Compute raw annual quarterly average from the last 4 quarters (or 3 if only 3 exist).
    4. Exclude exceptional outlier quarters (> +40% above raw average) and recompute adjusted average.
    5. Verify each of the latest 3 quarters is profitable (> 0) and >= (adjusted average * 0.80).
    """
    now_ts = int(time.time())
    start_ts = now_ts - int(2.2 * 365 * 86400)
    encoded = urllib.parse.quote(f"{symbol}.NS")
    params = (
        f"symbol={encoded}"
        f"&type=quarterlyNetIncome,quarterlyNetIncomeCommonStockholders"
        f"&period1={start_ts}&period2={now_ts}"
    )

    data = None
    last_err = None
    for host in ("query1.finance.yahoo.com", "query2.finance.yahoo.com"):
        url = f"https://{host}/ws/fundamentals-timeseries/v1/finance/timeseries/{encoded}?{params}"
        try:
            req = urllib.request.Request(url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            break
        except Exception as e:
            last_err = e

    if data is None:
        print(f"  [3Q fetch error] {symbol}: {last_err}")
        return False

    results = data.get("timeseries", {}).get("result", [])
    series_map = {}
    for block in results:
        for key in ("quarterlyNetIncome", "quarterlyNetIncomeCommonStockholders"):
            if key in block and isinstance(block[key], list):
                pts = {}
                for item in block[key]:
                    if not isinstance(item, dict):
                        continue
                    dt = item.get("asOfDate")
                    val = (item.get("reportedValue") or {}).get("raw")
                    if dt and is_num(val):
                        pts[dt] = float(val)
                if pts:
                    series_map[key] = [v for _, v in sorted(pts.items())]

    quarters = series_map.get("quarterlyNetIncome") or series_map.get("quarterlyNetIncomeCommonStockholders")
    if not quarters or len(quarters) < 3:
        print(f"  [3Q skipped] {symbol}: fewer than 3 quarters found")
        return False

    # Inspect trailing 4 quarters (1 full year) if available, otherwise last 3
    q_year = quarters[-4:] if len(quarters) >= 4 else quarters[-3:]

    # Rule: Even a single quarter in loss disqualifies the stock
    if any(q <= 0 for q in q_year):
        return False

    raw_avg = sum(q_year) / len(q_year)
    if raw_avg <= 0:
        return False

    # Exclude exceptional upside outlier quarters (> +40% above raw annual average)
    outlier_cap = raw_avg * (1.0 + Q_OUTLIER_ABOVE_PCT / 100.0)
    normal_quarters = [q for q in q_year if q <= outlier_cap]
    adj_avg = (sum(normal_quarters) / len(normal_quarters)) if normal_quarters else raw_avg

    # Verify the previous 3 quarters stay within -20% of the adjusted average and remain profitable
    floor_val = adj_avg * (1.0 - Q_MAX_DROP_PCT / 100.0)
    last_3 = q_year[-3:]
    return all(q > 0 and q >= floor_val for q in last_3)


def format_stock_lines(rows, upgraded_symbols=None):
    if not rows:
        return "\n• <i>None today</i>"
    upgraded_symbols = upgraded_symbols or set()
    lines = []
    for r in rows:
        sym = html.escape(r["Symbol"])
        sec = html.escape(r["Sector"])
        mcap_cr = r["MCap(Cr)"]
        small_cap_tag = (
            f" 🏷️ <b>[SMALL CAP • ₹{mcap_cr:,} Cr]</b>"
            if MIN_MCAP_CR <= mcap_cr < SMALL_CAP_MAX_CR
            else f" (₹{mcap_cr:,} Cr)"
        )
        upgrade_tag = " ⬆️ <b>[UPGRADED to P1]</b>" if r["Symbol"] in upgraded_symbols else ""

        pace_val = r.get("Pace_Vol_vs_20D")
        if is_num(pace_val):
            vol_str = f"Vol: <b>{r['Vol_vs_20D']}x</b> (Pace: <b>{pace_val}x</b>)"
        else:
            vol_str = f"Vol: <b>{r['Vol_vs_20D']}x</b>"

        candle_str = f" | RangePos: {r['Candle_Pos%']}%" if "Candle_Pos%" in r else ""
        earn_warn = r.get("Earnings_Warn") or ""
        earn_line = f"\n  ⚠️ <b>{html.escape(earn_warn)}</b> — gap risk" if earn_warn else ""

        lines.append(
            f"\n• <b>{sym}</b>{small_cap_tag}{upgrade_tag}\n"
            f"  Price: ₹{r['Price']} — <i>{sec}</i>\n"
            f"  {vol_str}{candle_str} | 52W: {r['52W_Dist%']}% | 50DMA: +{r['50DMA%']}%\n"
            f"  RSI(D/W): {r['RSI_14D']}/{r['RSI_W']} | ROCE: {r['ROCE%']}% | 3M: +{r['3M_Ret%']}%"
            f"{earn_line}"
        )
    return "".join(lines)


def send_dummy_intraday_test(dt_ist, time_str):
    """Sends a sample intraday alert to verify Telegram formatting without touching live cache."""
    sample_earn_date = (dt_ist + datetime.timedelta(days=3)).strftime("%d %b").lstrip("0")
    dummy_p1 = [
        {
            "Symbol": "TESTLARGE",
            "Sector": "Industrial Manufacturing",
            "Price": 1482.50,
            "MCap(Cr)": 28450,
            "ROCE%": 24.6,
            "52W_Dist%": -1.2,
            "50DMA%": 6.4,
            "RSI_14D": 63.2,
            "RSI_W": 67.8,
            "Vol_vs_20D": 0.81,
            "Pace_Vol_vs_20D": 2.15,
            "Candle_Pos%": 91,
            "3M_Ret%": 18.4,
            "Earnings_Warn": "",
        },
        {
            "Symbol": "TESTSMALL1",
            "Sector": "Specialty Chemicals",
            "Price": 642.10,
            "MCap(Cr)": 6850,
            "ROCE%": 21.3,
            "52W_Dist%": -0.4,
            "50DMA%": 8.1,
            "RSI_14D": 65.0,
            "RSI_W": 70.1,
            "Vol_vs_20D": 0.65,
            "Pace_Vol_vs_20D": 1.74,
            "Candle_Pos%": 84,
            "3M_Ret%": 22.7,
            "Earnings_Warn": f"Earnings in 3d ({sample_earn_date})",
        },
    ]
    dummy_p2 = [
        {
            "Symbol": "TESTSMALL2",
            "Sector": "Electronic Components",
            "Price": 915.00,
            "MCap(Cr)": 7920,
            "ROCE%": 19.8,
            "52W_Dist%": -2.8,
            "50DMA%": 4.2,
            "RSI_14D": 58.4,
            "RSI_W": 62.5,
            "Vol_vs_20D": 0.47,
            "Pace_Vol_vs_20D": 1.26,
            "Candle_Pos%": 77,
            "3M_Ret%": 15.1,
            "Earnings_Warn": "",
        },
    ]

    msg = (
        f"🧪 <b>[TEST MODE] NSE Intraday Breakout Alert</b> ({time_str})\n"
        f"<i>Dummy sample data — live deduplication cache was not modified.</i>\n"
        f"Nifty 50 3M Return: <b>10.5%</b>\n"
        f"Regime: <b>🟢 RISK-ON</b> | Nifty &gt; 20EMA &amp; 50DMA | VIX: 13.8\n\n"
        f"🚀 <b>PRIORITY 1: Breakout Picks (Vol/Pace ≥ {MIN_VOL_MULT}x)</b> [{len(dummy_p1)}]"
        f"{format_stock_lines(dummy_p1, upgraded_symbols={'TESTSMALL1'})}\n\n"
        f"👀 <b>PRIORITY 2: Coiled Watchlist (Vol/Pace {FALLBACK_VOL_MULT}x – {MIN_VOL_MULT - 0.01:.2f}x)</b> [{len(dummy_p2)}]"
        f"{format_stock_lines(dummy_p2)}"
    )
    send_telegram(msg)
    print("Dummy intraday test alert sent successfully.")


def fetch_high_gmp_mainboard_ipos():
    """
    Checks live Mainboard IPOs (Open or Upcoming) with GMP > 15%.
    Combines gmptoday.in's public JSON API and ipomarket.in's Mainboard GMP table.
    """
    found = {}

    # Source 1: gmptoday.in free public JSON feed
    try:
        req = urllib.request.Request("https://gmptoday.in/api/gmp.json", headers=HEADERS)
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        for ipo in data.get("ipos", []):
            seg = str(ipo.get("type") or ipo.get("segment") or ipo.get("category") or "").lower()
            if "sme" in seg:
                continue
            status = str(ipo.get("status") or "").lower()
            if any(w in status for w in ("closed", "listed", "allot")):
                continue

            gmp_pct = ipo.get("gmp_pct") or ipo.get("gmp_percent")
            gmp_rs = ipo.get("gmp_median") or ipo.get("gmp")
            upper_price = ipo.get("price_max") or ipo.get("upper_price") or ipo.get("issue_price")
            if gmp_pct is None and is_num(gmp_rs, upper_price) and upper_price > 0:
                gmp_pct = (gmp_rs / upper_price) * 100.0

            if is_num(gmp_pct) and float(gmp_pct) > MIN_IPO_GMP_PCT:
                name = str(ipo.get("name") or ipo.get("company") or "").strip()
                if name:
                    key = re.sub(r"[^a-z0-9]", "", name.lower())
                    found[key] = {
                        "name": name,
                        "gmp_pct": round(float(gmp_pct), 2),
                        "gmp_rs": f"₹{gmp_rs}" if is_num(gmp_rs) else "N/A",
                        "open_date": str(ipo.get("open_date") or ipo.get("open") or "TBA"),
                        "close_date": str(ipo.get("close_date") or ipo.get("close") or "TBA"),
                    }
    except Exception as e:
        print(f"gmptoday.in IPO check skipped: {e}")

    # Source 2: ipomarket.in Mainboard GMP table
    try:
        req = urllib.request.Request("https://www.ipomarket.in/gmp", headers=HEADERS)
        with urllib.request.urlopen(req, timeout=15) as resp:
            page = resp.read().decode("utf-8", errors="ignore")

        mb_start = re.search(r"Mainboard\s+IPO", page, re.IGNORECASE)
        if mb_start:
            section = page[mb_start.start():]
            sme_split = re.search(r"SME\s+IPO", section, re.IGNORECASE)
            if sme_split:
                section = section[:sme_split.start()]

            for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", section, re.DOTALL | re.IGNORECASE):
                cells = [
                    html.unescape(re.sub(r"<[^>]+>", " ", td)).strip()
                    for td in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.DOTALL | re.IGNORECASE)
                ]
                cells = [re.sub(r"\s+", " ", c) for c in cells if c]
                if len(cells) < 4:
                    continue
                row_text = " | ".join(cells)
                if re.search(r"\b(CLOSED|LISTED)\b", row_text, re.IGNORECASE):
                    continue
                if not re.search(r"\b(OPEN|UPCOMING)\b", row_text, re.IGNORECASE):
                    continue

                pct_match = re.search(r"([+-]?\d+(?:\.\d+)?)\s*%", row_text)
                if not pct_match:
                    continue
                gmp_pct = float(pct_match.group(1))
                if gmp_pct <= MIN_IPO_GMP_PCT:
                    continue

                rs_match = re.search(r"₹\s*(\d+(?:\.\d+)?)", " ".join(cells[2:]))
                dates = re.findall(r"\b\d{1,2}\s+[A-Za-z]{3}(?:\s+\d{4})?\b", row_text)
                name = re.sub(r"\b(OPEN|UPCOMING|MAINBOARD)\b.*", "", cells[0], flags=re.IGNORECASE).strip()
                if name:
                    key = re.sub(r"[^a-z0-9]", "", name.lower())
                    if key not in found:
                        found[key] = {
                            "name": name,
                            "gmp_pct": round(gmp_pct, 2),
                            "gmp_rs": f"₹{rs_match.group(1)}" if rs_match else "N/A",
                            "open_date": dates[0] if len(dates) >= 1 else "TBA",
                            "close_date": dates[1] if len(dates) >= 2 else "TBA",
                        }
    except Exception as e:
        print(f"ipomarket.in IPO check skipped: {e}")

    return sorted(found.values(), key=lambda x: x["gmp_pct"], reverse=True)


def get_daily_quote(dt_ist):
    idx = dt_ist.toordinal() % len(INVESTING_QUOTES)
    return INVESTING_QUOTES[idx]


def run_screener():
    dt = now_ist()
    today_str = dt.strftime("%Y-%m-%d")
    time_str = dt.strftime("%I:%M %p IST")

    mode = os.environ.get("RUN_MODE", "auto").strip().lower()
    bypass_hours = os.environ.get("BYPASS_HOURS", "false").strip().lower() == "true"

    # One-click dummy intraday format test
    if mode == "test_intraday":
        print(f"[{time_str}] Mode: TEST_INTRADAY | Sending dummy intraday sample to Telegram...")
        send_dummy_intraday_test(dt, time_str)
        return

    if mode == "auto":
        mode = "final" if (dt.hour > 15 or (dt.hour == 15 and dt.minute >= 30)) else "intraday"

    # Guard against 9:00 AM / 3:45 PM edge ticks from a generic 9-15 hourly cron
    if mode == "intraday" and not bypass_hours:
        mins_since_midnight = dt.hour * 60 + dt.minute
        if mins_since_midnight < (9 * 60 + 15) or mins_since_midnight > (15 * 60 + 30):
            print(f"[{time_str}] Outside NSE market hours (09:15–15:30 IST). Exiting silently.")
            return

    print(f"[{time_str}] Mode: {mode.upper()} | 1/4 Fetching NSE ₹{MIN_MCAP_CR:,} Cr+ universe...")
    universe = fetch_tv_universe()

    sector_buckets = {}
    for r in universe:
        sec = r.get("sector") or "Unknown"
        perf = r.get("Perf.3M")
        if is_num(perf):
            sector_buckets.setdefault(sec, []).append(perf)
    sector_median = {sec: statistics.median(vals) for sec, vals in sector_buckets.items()}

    shortlist = []
    for r in universe:
        ni_fy = r.get("net_income_fy")
        ni_ttm = r.get("net_income_ttm")
        ebit = r.get("ebit_ttm")
        ebitda = r.get("ebitda_ttm")
        assets = r.get("total_assets_fq")
        curr_liab = r.get("total_current_liabilities_fq")
        roe = r.get("return_on_equity")
        de = r.get("debt_to_equity_fq")
        cfo = r.get("cash_f_operating_activities_ttm")
        if cfo is None:
            cfo = r.get("cash_f_operating_activities_fy")

        close = r.get("close")
        high_52w = r.get("price_52_week_high")
        ema20 = r.get("EMA20")
        sma50 = r.get("SMA50")
        sma200 = r.get("SMA200")
        rsi_14 = r.get("RSI")
        rsi_1w = r.get("RSI|1W")
        perf_3m = r.get("Perf.3M")
        mcap = r.get("market_cap_basic")
        sec = r.get("sector") or "Unknown"

        if not is_num(
            ni_fy, ni_ttm, ebit, ebitda, assets, curr_liab,
            roe, de, cfo, close, high_52w, ema20, sma50, sma200,
            rsi_14, rsi_1w, perf_3m, mcap
        ):
            continue

        cap_employed = assets - curr_liab
        if cap_employed <= 0 or ebitda <= 0 or high_52w <= 0 or sma50 <= 0:
            continue

        roce = (ebit / cap_employed) * 100
        cfo_ebitda = (cfo / ebitda) * 100
        dist_52w = ((close - high_52w) / high_52w) * 100
        dist_50dma = ((close - sma50) / sma50) * 100
        sec_3m = sector_median.get(sec)

        if sec_3m is None:
            continue

        if (
            ni_fy > 0
            and ni_ttm > 0
            and roce > MIN_ROCE
            and roe > MIN_ROE
            and cfo_ebitda > MIN_CFO_EBITDA
            and de < MAX_DEBT_EQ
            and DIST_52W_MIN <= dist_52w <= DIST_52W_MAX
            and DIST_50DMA_MIN <= dist_50dma <= DIST_50DMA_MAX
            and close > ema20
            and close > sma50
            and close > sma200
            and RSI_DAILY_MIN <= rsi_14 <= RSI_DAILY_MAX
            and rsi_1w < RSI_WEEKLY_MAX
            and perf_3m > sec_3m
        ):
            r["_roce"] = roce
            r["_cfo_ebitda"] = cfo_ebitda
            r["_dist_52w"] = dist_52w
            r["_dist_50dma"] = dist_50dma
            shortlist.append(r)

    print(
        f"2/4 {len(shortlist)} stocks passed fast checks. "
        f"Verifying market regime, Nifty RS, 20D volume/pace, candle quality & 3Q profit consistency..."
    )
    regime = fetch_market_regime()
    nifty_3m = regime["nifty_3m"]
    regime_html = regime["html_line"]

    p1_rows, p2_rows, p3_rows = [], [], []
    for r in shortlist:
        sym = r["name"]
        if r["Perf.3M"] <= nifty_3m:
            print(f"  [Failed Nifty RS] {sym}: 3M={r['Perf.3M']:.1f}% <= Nifty {nifty_3m:.1f}%")
            continue
        try:
            # Check 20-day volume and daily OHLC candle (single Yahoo call)
            vols, latest_candle, prev_close, last_bar_date, quote_dt_ist = fetch_yahoo_history(
                f"{sym}.NS", range_str="2mo"
            )
            if len(vols) < 22:
                print(f"  [Skipped] {sym}: fewer than 22 volume sessions")
                continue

            today_vol = vols[-1]
            avg_20d_vol = sum(vols[-21:-1]) / 20
            raw_vol_ratio = today_vol / avg_20d_vol if avg_20d_vol > 0 else 0

            eff_vol_ratio, pace_vol_ratio = compute_volume_metrics(
                raw_vol_ratio, mode, dt, last_bar_date, quote_dt_ist
            )
            vol_log = (
                f"Vol={raw_vol_ratio:.2f}x (Pace={pace_vol_ratio:.2f}x)"
                if pace_vol_ratio is not None
                else f"Vol={raw_vol_ratio:.2f}x"
            )

            # In intraday mode, skip stocks below 1.0x effective volume before extra checks
            if mode == "intraday" and eff_vol_ratio < FALLBACK_VOL_MULT:
                print(f"  [Below Vol] {sym}: {vol_log} < {FALLBACK_VOL_MULT}x")
                continue

            # Breakout candle quality filter for P1 & P2 (green candle + top 30% of High-Low range)
            candle_ok, candle_pos_pct, candle_reason = check_breakout_candle_quality(
                latest_candle, prev_close
            )
            if eff_vol_ratio >= FALLBACK_VOL_MULT and not candle_ok:
                print(f"  [Failed Candle] {sym} ({vol_log}): {candle_reason}")
                continue

            # Strict 3-quarter profit consistency + zero-loss + outlier exclusion check
            if not check_quarterly_profit_consistency(sym):
                print(f"  [Failed 3Q Profit] {sym} ({vol_log})")
                continue

            mcap_cr = int(round(r["market_cap_basic"] / 1e7, 0))
            earnings_warn = get_earnings_warning(r.get("earnings_release_next_date"), dt)
            entry = {
                "Priority": "",
                "Symbol": sym,
                "Cap_Tier": "Small Cap" if mcap_cr < SMALL_CAP_MAX_CR else "Large/Mid Cap",
                "Sector": r.get("sector") or "Unknown",
                "Price": round(r["close"], 2),
                "MCap(Cr)": mcap_cr,
                "ROCE%": round(r["_roce"], 1),
                "ROE%": round(r["return_on_equity"], 1),
                "CFO/EBITDA%": round(r["_cfo_ebitda"], 1),
                "D/E": round(r["debt_to_equity_fq"], 2),
                "52W_Dist%": round(r["_dist_52w"], 2),
                "50DMA%": round(r["_dist_50dma"], 2),
                "RSI_14D": round(r["RSI"], 1),
                "RSI_W": round(r["RSI|1W"], 1),
                "Vol_vs_20D": round(raw_vol_ratio, 2),
                "Pace_Vol_vs_20D": round(pace_vol_ratio, 2) if pace_vol_ratio is not None else "",
                "Candle_Pos%": candle_pos_pct,
                "3M_Ret%": round(r["Perf.3M"], 1),
                "Nifty_3M%": round(nifty_3m, 1),
                "Earnings_Warn": earnings_warn,
            }

            if eff_vol_ratio >= MIN_VOL_MULT:
                entry["Priority"] = f"P1 ({MIN_VOL_MULT}x+)"
                p1_rows.append(entry)
            elif eff_vol_ratio >= FALLBACK_VOL_MULT:
                entry["Priority"] = f"P2 ({FALLBACK_VOL_MULT}x-{MIN_VOL_MULT}x)"
                p2_rows.append(entry)
            elif eff_vol_ratio >= WATCHLIST_VOL_MULT:
                entry["Priority"] = f"P3 ({WATCHLIST_VOL_MULT}x+)"
                p3_rows.append(entry)
        except Exception as e:
            print(f"  [Skip] {sym}: {e}")
            continue

    sort_vol = lambda x: x["Pace_Vol_vs_20D"] if is_num(x["Pace_Vol_vs_20D"]) else x["Vol_vs_20D"]
    p1_rows.sort(key=sort_vol, reverse=True)
    p2_rows.sort(key=sort_vol, reverse=True)
    p3_rows.sort(key=sort_vol, reverse=True)

    print(
        f"3/4 Nifty 50 3M: {nifty_3m:.1f}% | {regime['plain']} | "
        f"P1: {len(p1_rows)}, P2: {len(p2_rows)}, P3: {len(p3_rows)}"
    )

    state = load_daily_state(today_str)
    alerted = state["alerted"]  # {"SYMBOL": highest_rank} -> 1 = P2 (1.0x-1.49x), 2 = P1 (1.5x+)

    # ================= MODE 1: INTRADAY 15-MIN ALERT =================
    if mode == "intraday":
        new_p1, new_p2 = [], []
        upgraded = set()

        for row in p1_rows:
            sym = row["Symbol"]
            prev_rank = alerted.get(sym, 0)
            if prev_rank < 2:  # New entry OR upgraded from P2 (1) to P1 (2)
                if prev_rank == 1:
                    upgraded.add(sym)
                alerted[sym] = 2
                new_p1.append(row)

        for row in p2_rows:
            sym = row["Symbol"]
            prev_rank = alerted.get(sym, 0)
            if prev_rank < 1:  # Only alert if never seen today (ignore repeats or downgrades from P1)
                alerted[sym] = 1
                new_p2.append(row)

        save_daily_state(state)

        if not new_p1 and not new_p2:
            print("4/4 Intraday: No new >=1.0x entries or priority upgrades. Staying silent.")
            return

        msg_parts = [
            f"⚡ <b>NSE Intraday Breakout Alert</b> ({time_str})",
            f"Nifty 50 3M Return: <b>{nifty_3m:.1f}%</b>",
            regime_html,
        ]
        if new_p1:
            msg_parts.append(
                f"\n🚀 <b>PRIORITY 1: Breakout Picks (Vol/Pace ≥ {MIN_VOL_MULT}x)</b> [{len(new_p1)}]"
                f"{format_stock_lines(new_p1, upgraded)}"
            )
        if new_p2:
            msg_parts.append(
                f"\n👀 <b>PRIORITY 2: Coiled Watchlist (Vol/Pace {FALLBACK_VOL_MULT}x – {MIN_VOL_MULT - 0.01:.2f}x)</b> [{len(new_p2)}]"
                f"{format_stock_lines(new_p2)}"
            )

        send_telegram("\n".join(msg_parts))
        return

    # ================= MODE 2: 3:35 PM FINAL VERDICT =================
    save_daily_state(state)

    if p1_rows or p2_rows:
        verdict_msg = (
            f"🏁 <b>NSE Final Day Verdict</b> ({today_str} • {time_str})\n"
            f"Nifty 50 3M Return: <b>{nifty_3m:.1f}%</b>\n"
            f"{regime_html}\n\n"
            f"🚀 <b>PRIORITY 1: Breakout Picks (Vol ≥ {MIN_VOL_MULT}x)</b> [{len(p1_rows)}]"
            f"{format_stock_lines(p1_rows)}\n\n"
            f"👀 <b>PRIORITY 2: Coiled Watchlist (Vol {FALLBACK_VOL_MULT}x – {MIN_VOL_MULT - 0.01:.2f}x)</b> [{len(p2_rows)}]"
            f"{format_stock_lines(p2_rows)}"
        )
        export_rows = p1_rows + p2_rows
    elif p3_rows:
        verdict_msg = (
            f"🏁 <b>NSE Final Day Verdict</b> ({today_str} • {time_str})\n"
            f"Nifty 50 3M Return: <b>{nifty_3m:.1f}%</b>\n"
            f"{regime_html}\n\n"
            f"⚠️ <b>Market Advisory:</b> No high-conviction entry points with institutional volume "
            f"confirmation (≥ {FALLBACK_VOL_MULT}x) materialized today. Capital preservation is advised; "
            f"wait for volume expansion before committing capital.\n\n"
            f"📋 <b>PRIORITY 3: Low-Volume Watchlist (Vol ≥ {WATCHLIST_VOL_MULT}x)</b> [{len(p3_rows)}]\n"
            f"<i>Passed all fundamental, 3Q profit consistency, trend &amp; RS criteria:</i>"
            f"{format_stock_lines(p3_rows)}"
        )
        export_rows = p3_rows
    else:
        verdict_msg = (
            f"🏁 <b>NSE Final Day Verdict</b> ({today_str} • {time_str})\n"
            f"Nifty 50 3M Return: <b>{nifty_3m:.1f}%</b>\n"
            f"{regime_html}\n\n"
            f"⚠️ <b>Market Advisory:</b> No high-conviction entry points are available today. "
            f"Zero stocks met the baseline fundamental, quarterly profit consistency, trend, and RS criteria."
        )
        export_rows = []

    if export_rows:
        with open("nse_screener_picks.csv", "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=list(export_rows[0].keys()))
            writer.writeheader()
            writer.writerows(export_rows)

    # Message 1: Final Day Verdict (always sent)
    send_telegram(verdict_msg)

    # Message 2: Mainboard IPOs with GMP > 15% (ONLY sent if 1+ match exists)
    high_gmp_ipos = fetch_high_gmp_mainboard_ipos()
    if high_gmp_ipos:
        ipo_lines = [
            f"🔥 <b>High-GMP Mainboard IPO Alert (GMP &gt; {int(MIN_IPO_GMP_PCT)}%)</b>"
        ]
        for ipo in high_gmp_ipos:
            ipo_lines.append(
                f"\n• <b>{html.escape(ipo['name'])}</b>\n"
                f"  GMP: <b>+{ipo['gmp_pct']}%</b> ({html.escape(ipo['gmp_rs'])})\n"
                f"  Open: {html.escape(ipo['open_date'])} | Close: {html.escape(ipo['close_date'])}"
            )
        ipo_lines.append("\n<i>Note: GMP is unofficial grey-market data (sources: gmptoday.in / ipomarket.in).</i>")
        send_telegram("\n".join(ipo_lines))
    else:
        print("No Mainboard IPOs with GMP > 15% today; skipping IPO message.")

    # Message 3: Daily Stock Market & Investing Quote (always sent last)
    quote_text, quote_author = get_daily_quote(dt)
    quote_msg = (
        f"💡 <b>Daily Market Wisdom</b>\n\n"
        f"<i>“{html.escape(quote_text)}”</i>\n"
        f"— <b>{html.escape(quote_author)}</b>"
    )
    send_telegram(quote_msg)
    print("4/4 Final verdict sequence completed.")


if __name__ == "__main__":
    try:
        run_screener()
    except Exception as e:
        send_telegram(f"❌ <b>NSE Screener Error:</b>\n<code>{html.escape(str(e))}</code>")
        raise
