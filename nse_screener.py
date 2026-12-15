import csv
import datetime
import html
import json
import os
import re
import statistics
import time
import urllib.error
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

# Portfolio & swing-exit rules (2-3 month horizon)
SL_MIN_PCT            = 5.0      # Initial auto SL never tighter than -5%
SL_MAX_PCT            = 8.0      # Initial auto SL never wider than -8%
SL_DEFAULT_PCT        = 7.0      # Fallback SL if 20-EMA unavailable
EMERGENCY_BELOW_SL_PCT = 5.0     # Emergency alert when price drops 5%+ below active SL
BREAKEVEN_TRIGGER_PCT = 10.0     # Move SL to breakeven once peak gain reaches +10%
TRAIL_TRIGGER_PCT     = 15.0     # Activate trailing profit lock once peak gain reaches +15%
TRAIL_PULLBACK_PCT    = 8.0      # Trail SL at 8% below peak once +15% reached
SWING_REVIEW_DAYS     = 90       # 3-month holding review alert

# Mainboard IPO GMP rule (3:35 PM final run only)
MIN_IPO_GMP_PCT       = 15.0     # Only alert Mainboard IPOs strictly above 15% GMP
STATE_FILE            = "daily_state.json"
PORTFOLIO_FILE        = os.environ.get("PORTFOLIO_FILE", "portfolio.json").strip() or "portfolio.json"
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


def clean_symbol(raw_sym):
    sym = raw_sym.strip().upper()
    if sym.startswith("NSE:"):
        sym = sym[4:]
    if sym.endswith(".NS"):
        sym = sym[:-3]
    sym = re.sub(r"[^A-Z0-9&-]", "", sym)
    return sym


def parse_price(raw_price):
    cleaned = re.sub(r"[₹,\s]", "", raw_price.strip())
    val = float(cleaned)
    if val <= 0:
        raise ValueError("Price must be positive")
    return round(val, 2)


def get_earnings_warning(earnings_ts, dt_ist):
    """
    Returns a warning string if scheduled next earnings are within 0..EARNINGS_WARN_DAYS days,
    otherwise returns an empty string (never rejects stocks with missing dates).
    """
    if not is_num(earnings_ts) or earnings_ts <= 0:
        return ""
    try:
        ts = float(earnings_ts)
        if ts > 1e12:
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
        return raw_vol_ratio, None

    now_mins = (dt_ist.hour * 60 + dt_ist.minute) - (9 * 60 + 15)
    eff_mins = now_mins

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
                if not isinstance(data.get("emergency_alerted"), dict):
                    data["emergency_alerted"] = {}
                return data
        except Exception:
            pass
    return {"date": today_str, "alerted": {}, "emergency_alerted": {}}


def save_daily_state(state):
    with open(STATE_FILE, "w", encoding="utf-8") as f:
        json.dump(state, f, indent=2)


def load_portfolio():
    data = {"last_update_id": 0, "users": {}}
    if os.path.exists(PORTFOLIO_FILE):
        try:
            with open(PORTFOLIO_FILE, "r", encoding="utf-8") as f:
                loaded = json.load(f)
            if isinstance(loaded, dict):
                data["last_update_id"] = int(loaded.get("last_update_id", 0))
                if isinstance(loaded.get("users"), dict):
                    data["users"] = loaded["users"]
        except Exception as e:
            print(f"Warning loading {PORTFOLIO_FILE}: {e}")

    owner_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if owner_id and owner_id not in data["users"]:
        data["users"][owner_id] = {
            "name": "Owner",
            "active": True,
            "holdings": {},
        }
    return data


def save_portfolio(portfolio):
    with open(PORTFOLIO_FILE, "w", encoding="utf-8") as f:
        json.dump(portfolio, f, indent=2, sort_keys=True)


def get_active_user_ids(portfolio):
    ids = [uid for uid, info in portfolio.get("users", {}).items() if info.get("active", True)]
    owner_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not ids and owner_id:
        ids = [owner_id]
    return ids


def send_telegram(html_message, chat_id=None):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    target_id = str(chat_id or os.environ.get("TELEGRAM_CHAT_ID", "")).strip()
    if not token or not target_id:
        print("Telegram credentials not set; skipping message delivery.")
        return True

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
            "chat_id": target_id,
            "text": chunk,
            "parse_mode": "HTML",
            "disable_web_page_preview": "true",
        }).encode("utf-8")
        req = urllib.request.Request(api_url, data=payload, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=15) as resp:
                if resp.status != 200:
                    print(f"Telegram API warning: HTTP {resp.status}")
        except urllib.error.HTTPError as e:
            print(f"Telegram send error: HTTP {e.code} {e.reason}")
            return False
        except Exception as e:
            print(f"Telegram send error: {type(e).__name__}")
            return False
        time.sleep(0.25)
    print("Sent notification to Telegram!")
    return True


def broadcast_telegram(html_message, user_ids):
    for uid in user_ids:
        send_telegram(html_message, chat_id=uid)


ANALYZE_FIELDS = FIELDS + ["description"]


def fetch_tv_universe(apply_mcap_filter=True, columns=None):
    cols = columns or FIELDS
    filters = [{"left": "type", "operation": "equal", "right": "stock"}]
    if apply_mcap_filter:
        filters.insert(0, {"left": "market_cap_basic", "operation": "greater", "right": MIN_MCAP_CR * 1e7})

    url = "https://scanner.tradingview.com/india/scan"
    payload = {
        "filter": filters,
        "options": {"lang": "en"},
        "markets": ["india"],
        "symbols": {"query": {"types": []}, "tickers": []},
        "columns": cols,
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
            rows.append(dict(zip(cols, item.get("d", []))))
    return rows


def compute_sector_medians(universe):
    sector_buckets = {}
    for r in universe:
        sec = r.get("sector") or "Unknown"
        perf = r.get("Perf.3M")
        if is_num(perf):
            sector_buckets.setdefault(sec, []).append(perf)
    return {sec: statistics.median(vals) for sec, vals in sector_buckets.items()}


def resolve_nse_stock_for_analysis(query, full_universe=None):
    """
    Resolves an NSE ticker or company name for /analyze without enforcing MIN_MCAP_CR.
    Returns (row_dict_or_None, full_universe_list_or_None).
    """
    raw_query = (query or "").strip()
    if not raw_query:
        return None, full_universe

    sym = clean_symbol(raw_query)
    if sym and " " not in raw_query:
        try:
            url = "https://scanner.tradingview.com/india/scan"
            payload = {
                "symbols": {"tickers": [f"NSE:{sym}"]},
                "columns": ANALYZE_FIELDS,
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
                vals = item.get("d", [])
                if item.get("s") == f"NSE:{sym}" and vals:
                    row = dict(zip(ANALYZE_FIELDS, vals))
                    if row.get("name"):
                        return row, full_universe
        except Exception:
            pass

    if full_universe is None:
        full_universe = fetch_tv_universe(apply_mcap_filter=False, columns=ANALYZE_FIELDS)

    q_upper = raw_query.upper()
    q_norm = re.sub(r"[^A-Z0-9]", "", q_upper)

    if sym:
        for row in full_universe:
            if (row.get("name") or "").upper() == sym:
                return row, full_universe

    for row in full_universe:
        desc = (row.get("description") or "").upper()
        name = (row.get("name") or "").upper()
        if desc == q_upper or (q_norm and re.sub(r"[^A-Z0-9]", "", desc) == q_norm):
            return row, full_universe

    for row in full_universe:
        desc = (row.get("description") or "").upper()
        name = (row.get("name") or "").upper()
        if q_upper in desc or (sym and sym in name):
            return row, full_universe

    return None, full_universe


def fetch_live_prices_batch(symbols):
    """
    Fast intraday live-price-only lookup for held stocks.
    Uses one batch TradingView request with Yahoo Finance fallback for any missing tickers.
    """
    unique_syms = sorted({clean_symbol(s) for s in symbols if clean_symbol(s)})
    prices = {}
    if not unique_syms:
        return prices

    try:
        url = "https://scanner.tradingview.com/india/scan"
        payload = {
            "symbols": {"tickers": [f"NSE:{s}" for s in unique_syms]},
            "columns": ["close"],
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
            sym = item.get("s", "").replace("NSE:", "")
            vals = item.get("d", [])
            if sym and vals and is_num(vals[0]):
                prices[sym] = float(vals[0])
    except Exception as e:
        print(f"Batch live price TradingView fetch skipped: {e}")

    for sym in unique_syms:
        if sym in prices:
            continue
        try:
            encoded = urllib.parse.quote(f"{sym}.NS")
            yh_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=5d&interval=1d"
            req = urllib.request.Request(yh_url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=12) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            res = data["chart"]["result"][0]
            rmp = res.get("meta", {}).get("regularMarketPrice")
            if is_num(rmp):
                prices[sym] = float(rmp)
            else:
                closes = [c for c in res["indicators"]["quote"][0].get("close", []) if is_num(c)]
                if closes:
                    prices[sym] = float(closes[-1])
        except Exception as e:
            print(f"  [Live price fallback failed] {type(e).__name__}")

    return prices


def fetch_holding_stats_batch(symbols):
    """
    Full daily stats lookup (close, day high, 20-EMA, 50-DMA) for held stocks.
    Used at 3:35 PM final review and when calculating auto stop-loss on /bought.
    """
    unique_syms = sorted({clean_symbol(s) for s in symbols if clean_symbol(s)})
    stats = {}
    if not unique_syms:
        return stats

    try:
        url = "https://scanner.tradingview.com/india/scan"
        payload = {
            "symbols": {"tickers": [f"NSE:{s}" for s in unique_syms]},
            "columns": ["close", "high", "EMA20", "SMA50"],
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
            sym = item.get("s", "").replace("NSE:", "")
            vals = item.get("d", [])
            if sym and len(vals) >= 4 and is_num(vals[0]):
                stats[sym] = {
                    "close": float(vals[0]),
                    "high": float(vals[1]) if is_num(vals[1]) else float(vals[0]),
                    "ema20": float(vals[2]) if is_num(vals[2]) else None,
                    "sma50": float(vals[3]) if is_num(vals[3]) else None,
                }
    except Exception as e:
        print(f"Batch holding stats TradingView fetch skipped: {e}")

    for sym in unique_syms:
        if sym in stats and is_num(stats[sym].get("close"), stats[sym].get("ema20")):
            continue
        try:
            encoded = urllib.parse.quote(f"{sym}.NS")
            yh_url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range=4mo&interval=1d"
            req = urllib.request.Request(yh_url, headers=HEADERS)
            with urllib.request.urlopen(req, timeout=15) as resp:
                data = json.loads(resp.read().decode("utf-8"))
            res = data["chart"]["result"][0]
            quote = res["indicators"]["quote"][0]
            closes = [c for c in quote.get("close", []) if is_num(c)]
            highs = [h for h in quote.get("high", []) if is_num(h)]
            if closes:
                cur_close = float(closes[-1])
                cur_high = float(highs[-1]) if highs else cur_close
                ema20 = calc_ema(closes, 20)
                sma50 = (sum(closes[-50:]) / 50.0) if len(closes) >= 50 else None
                prev = stats.get(sym, {})
                stats[sym] = {
                    "close": prev.get("close", cur_close),
                    "high": prev.get("high", cur_high),
                    "ema20": prev.get("ema20") if is_num(prev.get("ema20")) else ema20,
                    "sma50": prev.get("sma50") if is_num(prev.get("sma50")) else sma50,
                }
        except Exception as e:
            print(f"  [Holding stats fallback failed] {type(e).__name__}")

    return stats


def calc_initial_stop_loss(buy_price, ema20):
    """
    Sets initial SL ~1% below 20-EMA, clamped strictly between -5% and -8% of buy price.
    Falls back to -7% if 20-EMA is unavailable.
    """
    sl_floor = buy_price * (1.0 - SL_MAX_PCT / 100.0)
    sl_ceil = buy_price * (1.0 - SL_MIN_PCT / 100.0)

    if is_num(ema20) and ema20 > 0:
        raw_sl = ema20 * 0.99
        if raw_sl < sl_floor:
            return round(sl_floor, 2), f"capped -{int(SL_MAX_PCT)}%"
        if raw_sl > sl_ceil:
            return round(sl_ceil, 2), f"capped -{int(SL_MIN_PCT)}%"
        pct = ((raw_sl - buy_price) / buy_price) * 100.0
        return round(raw_sl, 2), f"20EMA ({pct:.1f}%)"

    return round(buy_price * (1.0 - SL_DEFAULT_PCT / 100.0), 2), f"default -{int(SL_DEFAULT_PCT)}%"


def get_help_message():
    return (
        "🤖 <b>NSE Screener &amp; Swing Portfolio Bot</b>\n\n"
        "<b>Commands:</b>\n"
        "• <code>/bought RELIANCE 1278.80</code> — Track a stock &amp; auto-set stop-loss\n"
        "• <code>/sold RELIANCE 1350</code> — Close position &amp; stop tracking\n"
        "• <code>/sl RELIANCE 1240</code> — Manually update your stop-loss\n"
        "• <code>/holdings</code> — View your live P&amp;L, stop-loss &amp; days held\n"
        "• <code>/analyze RELIANCE</code> (or <code>/analyse</code>) — 12-point check, profit graph &amp; verdict\n"
        "• <code>/start</code> — Subscribe to all alerts\n"
        "• <code>/stop</code> — Mute alerts\n\n"
        "<b>Automatic Exit Protection (2–3 Month Swings):</b>\n"
        f"• Auto initial SL: 20-EMA based (capped -{int(SL_MIN_PCT)}% to -{int(SL_MAX_PCT)}%)\n"
        f"• Breakeven lock: SL moves to buy price at +{int(BREAKEVEN_TRIGGER_PCT)}% gain\n"
        f"• Profit trail: Trails -{int(TRAIL_PULLBACK_PCT)}% below peak (or &lt;20EMA) after +{int(TRAIL_TRIGGER_PCT)}% gain\n"
        f"• Emergency intraday alert: Fires every 15m if price drops {int(EMERGENCY_BELOW_SL_PCT)}%+ below SL\n"
        f"• Post-3M pullback exit: After {SWING_REVIEW_DAYS}+ days, lets winners run until a profit-scaled pullback occurs\n\n"
        "<i>Note: Commands are processed 24/7 (including weekends) on scheduled runs.</i>"
    )


def process_telegram_commands(portfolio, dt_ist):
    """
    Polls unread Telegram commands via getUpdates and updates each user's
    independent portfolio inside portfolio.json.
    """
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        return False

    offset = int(portfolio.get("last_update_id", 0)) + 1
    url = f"https://api.telegram.org/bot{token}/getUpdates?offset={offset}&timeout=0"
    try:
        req = urllib.request.Request(url, headers=HEADERS)
        with urllib.request.urlopen(req, timeout=15) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except Exception as e:
        print(f"Telegram getUpdates skipped: {e}")
        return False

    if not data.get("ok"):
        return False

    updates = data.get("result", [])
    if not updates:
        return False

    today_str = dt_ist.strftime("%Y-%m-%d")
    changed = False
    analyze_ctx = {"universe": None, "sector_median": None, "regime": None}

    for upd in updates:
        upd_id = upd.get("update_id")
        if isinstance(upd_id, int) and upd_id > portfolio.get("last_update_id", 0):
            portfolio["last_update_id"] = upd_id
            changed = True

        msg = upd.get("message") or upd.get("edited_message")
        if not isinstance(msg, dict):
            continue
        text = (msg.get("text") or "").strip()
        if not text.startswith("/"):
            continue

        chat = msg.get("chat") or {}
        chat_id = str(chat.get("id", "")).strip()
        if not chat_id:
            continue

        from_user = msg.get("from") or {}
        user_name = (
            from_user.get("first_name")
            or chat.get("first_name")
            or chat.get("title")
            or "Trader"
        )

        users = portfolio.setdefault("users", {})
        if chat_id not in users:
            users[chat_id] = {"name": user_name, "active": True, "holdings": {}}
            changed = True
        else:
            users[chat_id]["name"] = user_name
            users[chat_id].setdefault("holdings", {})

        user = users[chat_id]
        parts = text.split()
        cmd = parts[0].split("@")[0].lower()

        if cmd in ("/start", "/help"):
            if cmd == "/start" and not user.get("active", True):
                user["active"] = True
                changed = True
            welcome = (
                f"👋 Welcome <b>{html.escape(user_name)}</b>! You're subscribed to NSE breakout alerts "
                f"and your personal swing portfolio tracker.\n\n{get_help_message()}"
                if cmd == "/start"
                else get_help_message()
            )
            send_telegram(welcome, chat_id=chat_id)

        elif cmd == "/stop":
            user["active"] = False
            changed = True
            send_telegram(
                "🔕 Alerts muted. Send <code>/start</code> anytime to resume screener and portfolio alerts.",
                chat_id=chat_id,
            )

        elif cmd == "/bought":
            if len(parts) < 3:
                send_telegram(
                    "⚠️ Usage: <code>/bought SYMBOL PRICE</code>\nExample: <code>/bought RELIANCE 1278.80</code>",
                    chat_id=chat_id,
                )
                continue

            sym = clean_symbol(parts[1])
            try:
                buy_price = parse_price(parts[2])
            except Exception:
                send_telegram(
                    f"⚠️ Invalid price: <code>{html.escape(parts[2])}</code>. Example: <code>/bought RELIANCE 1278.80</code>",
                    chat_id=chat_id,
                )
                continue

            if not sym:
                send_telegram("⚠️ Please enter a valid NSE stock symbol.", chat_id=chat_id)
                continue

            stats_map = fetch_holding_stats_batch([sym])
            st = stats_map.get(sym)
            if not st:
                send_telegram(
                    f"⚠️ Couldn't find <b>NSE:{html.escape(sym)}</b>. Check the exact NSE ticker and try again.",
                    chat_id=chat_id,
                )
                continue

            live_price = st["close"]
            ema20 = st.get("ema20")
            existing = user["holdings"].get(sym)
            was_existing = existing is not None

            if was_existing:
                buy_price = round((existing["buy_price"] + buy_price) / 2.0, 2)
                buy_date = existing.get("buy_date", today_str)
                peak_price = round(max(existing.get("peak_price", buy_price), buy_price, live_price), 2)
            else:
                buy_date = today_str
                peak_price = round(max(buy_price, live_price), 2)

            sl_price, sl_src = calc_initial_stop_loss(buy_price, ema20)
            emerg_price = round(sl_price * (1.0 - EMERGENCY_BELOW_SL_PCT / 100.0), 2)

            user["active"] = True
            user["holdings"][sym] = {
                "buy_price": buy_price,
                "buy_date": buy_date,
                "stop_loss": sl_price,
                "sl_source": sl_src,
                "peak_price": peak_price,
                "breakeven_done": False,
                "trail_active": False,
            }
            changed = True

            header = (
                f"🔄 <b>Updated Holding: {html.escape(sym)}</b> (averaged entry)"
                if was_existing
                else f"✅ <b>Now Tracking: {html.escape(sym)}</b>"
            )
            reply = (
                f"{header}\n"
                f"• Buy Price: <b>₹{buy_price}</b> (Live: ₹{live_price:.2f})\n"
                f"• Auto Stop-Loss: <b>₹{sl_price}</b> <i>({html.escape(sl_src)})</i>\n"
                f"• Intraday Emergency Alert: <b>≤ ₹{emerg_price}</b> (-{int(EMERGENCY_BELOW_SL_PCT)}% below SL)\n"
                f"• Breakeven Lock at +{int(BREAKEVEN_TRIGGER_PCT)}%: ₹{round(buy_price * (1 + BREAKEVEN_TRIGGER_PCT / 100), 2)}\n"
                f"• Profit Trail starts at +{int(TRAIL_TRIGGER_PCT)}%: ₹{round(buy_price * (1 + TRAIL_TRIGGER_PCT / 100), 2)}\n\n"
                f"<i>Use <code>/sl {html.escape(sym)} PRICE</code> to adjust SL or "
                f"<code>/sold {html.escape(sym)} PRICE</code> when you exit.</i>"
            )
            send_telegram(reply, chat_id=chat_id)

        elif cmd == "/sl":
            if len(parts) < 3:
                send_telegram(
                    "⚠️ Usage: <code>/sl SYMBOL PRICE</code>\nExample: <code>/sl RELIANCE 1240</code>",
                    chat_id=chat_id,
                )
                continue

            sym = clean_symbol(parts[1])
            if sym not in user["holdings"]:
                send_telegram(
                    f"⚠️ <b>{html.escape(sym)}</b> is not in your tracked holdings. Add it first with <code>/bought</code>.",
                    chat_id=chat_id,
                )
                continue

            try:
                new_sl = parse_price(parts[2])
            except Exception:
                send_telegram(f"⚠️ Invalid stop-loss price: <code>{html.escape(parts[2])}</code>", chat_id=chat_id)
                continue

            user["holdings"][sym]["stop_loss"] = new_sl
            user["holdings"][sym]["sl_source"] = "manual"
            changed = True

            emerg_price = round(new_sl * (1.0 - EMERGENCY_BELOW_SL_PCT / 100.0), 2)
            send_telegram(
                f"🛡️ <b>Stop-Loss Updated: {html.escape(sym)}</b>\n"
                f"• New Stop-Loss: <b>₹{new_sl}</b> (manual)\n"
                f"• Intraday Emergency Alert: <b>≤ ₹{emerg_price}</b>",
                chat_id=chat_id,
            )

        elif cmd == "/sold":
            if len(parts) < 2:
                send_telegram(
                    "⚠️ Usage: <code>/sold SYMBOL PRICE</code>\nExample: <code>/sold RELIANCE 1350</code>",
                    chat_id=chat_id,
                )
                continue

            sym = clean_symbol(parts[1])
            if sym not in user["holdings"]:
                send_telegram(
                    f"ℹ️ <b>{html.escape(sym)}</b> is not currently in your holdings.",
                    chat_id=chat_id,
                )
                continue

            holding = user["holdings"].pop(sym)
            changed = True

            sell_price = None
            if len(parts) >= 3:
                try:
                    sell_price = parse_price(parts[2])
                except Exception:
                    sell_price = None

            if sell_price is None:
                live_map = fetch_live_prices_batch([sym])
                sell_price = round(live_map[sym], 2) if sym in live_map else holding["buy_price"]

            buy_price = holding["buy_price"]
            pnl_pct = ((sell_price - buy_price) / buy_price) * 100.0
            try:
                days_held = (dt_ist.date() - datetime.date.fromisoformat(holding["buy_date"])).days
            except Exception:
                days_held = 0

            emoji = "🎉" if pnl_pct >= 0 else "📉"
            sign = "+" if pnl_pct >= 0 else ""
            send_telegram(
                f"{emoji} <b>Closed Position: {html.escape(sym)}</b>\n"
                f"• Buy: ₹{buy_price} → Sell: <b>₹{sell_price}</b>\n"
                f"• Realized P&amp;L: <b>{sign}{pnl_pct:.2f}%</b> | Held: {days_held}d\n"
                f"<i>Stopped tracking {html.escape(sym)} for your portfolio.</i>",
                chat_id=chat_id,
            )

        elif cmd == "/holdings":
            holdings = user.get("holdings", {})
            if not holdings:
                send_telegram(
                    "📂 You have no tracked holdings yet.\n"
                    "Add one with <code>/bought RELIANCE 1278.80</code>.",
                    chat_id=chat_id,
                )
                continue

            live_map = fetch_live_prices_batch(list(holdings.keys()))
            lines = [f"📊 <b>Your Tracked Holdings</b> ({len(holdings)})"]
            for sym, h in sorted(holdings.items()):
                buy_p = h["buy_price"]
                sl_p = h["stop_loss"]
                emerg_p = round(sl_p * (1.0 - EMERGENCY_BELOW_SL_PCT / 100.0), 2)
                live_p = live_map.get(sym)
                try:
                    days = (dt_ist.date() - datetime.date.fromisoformat(h["buy_date"])).days
                except Exception:
                    days = 0

                if is_num(live_p):
                    pnl = ((live_p - buy_p) / buy_p) * 100.0
                    sign = "+" if pnl >= 0 else ""
                    price_str = f"Live: <b>₹{live_p:.2f}</b> ({sign}{pnl:.1f}%)"
                else:
                    price_str = "Live: N/A"

                lines.append(
                    f"\n• <b>{html.escape(sym)}</b> ({days}d held)\n"
                    f"  Buy: ₹{buy_p} | {price_str}\n"
                    f"  SL: <b>₹{sl_p}</b> <i>({html.escape(h.get('sl_source', 'auto'))})</i> | "
                    f"Emerg: ₹{emerg_p} | Peak: ₹{h.get('peak_price', buy_p)}"
                )
            send_telegram("\n".join(lines), chat_id=chat_id)

        elif cmd in ("/analyze", "/analyse"):
            query = " ".join(parts[1:]).strip()
            if not query:
                send_telegram(
                    "⚠️ Usage: <code>/analyze SYMBOL</code> (or <code>/analyse SYMBOL</code>)\n"
                    "Example: <code>/analyze RELIANCE</code>",
                    chat_id=chat_id,
                )
                continue

            try:
                row, analyze_ctx["universe"] = resolve_nse_stock_for_analysis(
                    query, analyze_ctx["universe"]
                )
            except Exception:
                send_telegram(
                    "⚠️ Unable to reach NSE market data right now. Please try again shortly.",
                    chat_id=chat_id,
                )
                continue

            if not row:
                send_telegram(
                    f"⚠️ Couldn't find an NSE stock matching <code>{html.escape(query)}</code>. "
                    "Try the exact NSE ticker (e.g. <code>/analyze RELIANCE</code>).",
                    chat_id=chat_id,
                )
                continue

            if analyze_ctx["sector_median"] is None:
                if analyze_ctx["universe"] is None:
                    try:
                        analyze_ctx["universe"] = fetch_tv_universe(
                            apply_mcap_filter=False, columns=ANALYZE_FIELDS
                        )
                    except Exception:
                        analyze_ctx["universe"] = []
                analyze_ctx["sector_median"] = compute_sector_medians(analyze_ctx["universe"])

            if analyze_ctx["regime"] is None:
                try:
                    analyze_ctx["regime"] = fetch_market_regime()
                except Exception:
                    analyze_ctx["regime"] = {
                        "nifty_3m": None,
                        "vix": None,
                        "label": "⚪ NEUTRAL",
                        "html_line": "Regime: <b>⚪ NEUTRAL</b> | Market data N/A",
                        "plain": "⚪ NEUTRAL | Market data N/A",
                    }

            report_html = build_stock_analysis_message(
                row,
                dt_ist,
                analyze_ctx["sector_median"],
                analyze_ctx["regime"],
            )
            send_telegram(report_html, chat_id=chat_id)
        else:
            send_telegram(
                f"❓ Unknown command <code>{html.escape(cmd)}</code>.\nSend <code>/help</code> to see available commands.",
                chat_id=chat_id,
            )

    return changed


def evaluate_intraday_emergencies(portfolio, state):
    """
    Intraday 15-minute live-price-only check across all active users' holdings.
    Triggers Emergency Sell strictly when live_price <= stop_loss * (1 - 5%).
    Returns {chat_id: [alert_dict, ...]} for newly triggered emergencies today.
    """
    active_ids = get_active_user_ids(portfolio)
    all_syms = set()
    for uid in active_ids:
        holdings = portfolio.get("users", {}).get(uid, {}).get("holdings", {})
        all_syms.update(holdings.keys())

    if not all_syms:
        return {}

    live_prices = fetch_live_prices_batch(list(all_syms))
    emerg_state = state.setdefault("emergency_alerted", {})
    user_alerts = {}

    for uid in active_ids:
        holdings = portfolio.get("users", {}).get(uid, {}).get("holdings", {})
        if not holdings:
            continue

        already_sent = set(emerg_state.get(uid, []))
        triggered = []

        for sym, h in sorted(holdings.items()):
            if sym in already_sent:
                continue
            price = live_prices.get(sym)
            if not is_num(price):
                continue

            sl = h["stop_loss"]
            emerg_level = round(sl * (1.0 - EMERGENCY_BELOW_SL_PCT / 100.0), 2)
            if price <= emerg_level:
                buy_p = h["buy_price"]
                pnl_pct = ((price - buy_p) / buy_p) * 100.0
                below_sl_pct = ((price - sl) / sl) * 100.0
                triggered.append({
                    "symbol": sym,
                    "price": round(price, 2),
                    "buy_price": buy_p,
                    "stop_loss": sl,
                    "emerg_level": emerg_level,
                    "pnl_pct": round(pnl_pct, 1),
                    "below_sl_pct": round(below_sl_pct, 1),
                })
                already_sent.add(sym)

        if triggered:
            emerg_state[uid] = sorted(already_sent)
            user_alerts[uid] = triggered

    return user_alerts


def format_intraday_emergency_block(alerts):
    lines = [
        f"\n🚨 <b>EMERGENCY SELL ALERT (≥ {int(EMERGENCY_BELOW_SL_PCT)}% Below Stop-Loss)</b>"
    ]
    for a in alerts:
        sign = "+" if a["pnl_pct"] >= 0 else ""
        lines.append(
            f"\n• <b>{html.escape(a['symbol'])}</b> — <b>EXIT IMMEDIATELY</b>\n"
            f"  Live: <b>₹{a['price']}</b> ({a['below_sl_pct']:.1f}% below SL ₹{a['stop_loss']})\n"
            f"  Buy: ₹{a['buy_price']} | P&amp;L: <b>{sign}{a['pnl_pct']:.1f}%</b>\n"
            f"  <i>Send <code>/sold {html.escape(a['symbol'])} {a['price']}</code> once exited.</i>"
        )
    return "".join(lines)


def get_post_3m_pullback_rule(peak_gain_pct):
    """
    Returns (max_pullback_pct, ma_label) scaled by peak profit for holdings >= SWING_REVIEW_DAYS:
    - >= +25% peak gain: tighter 6.0% pullback or < 20-EMA to protect big gains
    - +10% to < +25% peak gain: 8.0% pullback or < 20-EMA
    - < +10% peak gain: 5.0% pullback or < 50-DMA
    """
    if peak_gain_pct >= 25.0:
        return 6.0, "20-EMA"
    if peak_gain_pct >= 10.0:
        return 8.0, "20-EMA"
    return 5.0, "50-DMA"


def evaluate_final_holdings(portfolio, dt_ist):
    """
    3:35 PM full daily evaluation across all active users' holdings.
    Updates peak prices and trailing stop-losses, and returns:
      (user_exit_blocks: {uid: html_str}, portfolio_changed: bool)
    Only attaches a block to a user's Final Day Verdict when at least one sell/review trigger fires.
    """
    active_ids = get_active_user_ids(portfolio)
    all_syms = set()
    for uid in active_ids:
        holdings = portfolio.get("users", {}).get(uid, {}).get("holdings", {})
        all_syms.update(holdings.keys())

    if not all_syms:
        return {}, False

    stats_map = fetch_holding_stats_batch(list(all_syms))
    user_blocks = {}
    portfolio_changed = False

    for uid in active_ids:
        holdings = portfolio.get("users", {}).get(uid, {}).get("holdings", {})
        if not holdings:
            continue

        triggers = []
        for sym, h in sorted(holdings.items()):
            st = stats_map.get(sym)
            if not st or not is_num(st.get("close")):
                continue

            close = round(st["close"], 2)
            day_high = st.get("high") if is_num(st.get("high")) else close
            ema20 = st.get("ema20")
            sma50 = st.get("sma50")
            buy_p = h["buy_price"]

            old_peak = h.get("peak_price", buy_p)
            new_peak = round(max(old_peak, close, day_high), 2)
            if new_peak > old_peak:
                h["peak_price"] = new_peak
                portfolio_changed = True

            pnl_pct = ((close - buy_p) / buy_p) * 100.0
            peak_gain_pct = ((new_peak - buy_p) / buy_p) * 100.0
            try:
                days_held = (dt_ist.date() - datetime.date.fromisoformat(h["buy_date"])).days
            except Exception:
                days_held = 0

            # Auto-upgrade SL to breakeven at +10% peak gain (never lowers SL)
            if peak_gain_pct >= BREAKEVEN_TRIGGER_PCT and not h.get("breakeven_done"):
                h["breakeven_done"] = True
                if h["stop_loss"] < buy_p:
                    h["stop_loss"] = round(buy_p, 2)
                    h["sl_source"] = f"breakeven (+{int(BREAKEVEN_TRIGGER_PCT)}%)"
                portfolio_changed = True

            # Auto-trail SL at -8% below peak once +15% peak gain is reached
            if peak_gain_pct >= TRAIL_TRIGGER_PCT:
                if not h.get("trail_active"):
                    h["trail_active"] = True
                    portfolio_changed = True
                trail_sl = round(new_peak * (1.0 - TRAIL_PULLBACK_PCT / 100.0), 2)
                if trail_sl > h["stop_loss"]:
                    h["stop_loss"] = trail_sl
                    h["sl_source"] = f"trail -{int(TRAIL_PULLBACK_PCT)}% peak"
                    portfolio_changed = True

            sl = h["stop_loss"]
            emerg_level = round(sl * (1.0 - EMERGENCY_BELOW_SL_PCT / 100.0), 2)

            action = None
            reason = ""
            if close <= emerg_level:
                below_sl = ((close - sl) / sl) * 100.0
                action = "🚨 EMERGENCY SELL"
                reason = f"Closed {below_sl:.1f}% below SL ₹{sl}"
            elif peak_gain_pct >= TRAIL_TRIGGER_PCT and (close <= sl or (is_num(ema20) and close < ema20)):
                action = "💰 SELL — Lock Profit"
                if close <= sl:
                    reason = f"Pullback hit trailing SL ₹{sl} (Peak: ₹{new_peak}, +{peak_gain_pct:.1f}%)"
                else:
                    reason = f"Closed below 20-EMA (₹{ema20:.2f}) after +{peak_gain_pct:.1f}% rally"
            elif close <= sl:
                action = "🛑 SELL — Stop-Loss Hit"
                reason = f"Closed at/below SL ₹{sl} ({h.get('sl_source', 'auto')})"
            elif days_held >= SWING_REVIEW_DAYS:
                max_pb_pct, ma_label = get_post_3m_pullback_rule(peak_gain_pct)
                drawdown_pct = ((new_peak - close) / new_peak) * 100.0 if new_peak > 0 else 0.0
                ma_val = ema20 if ma_label == "20-EMA" else sma50
                below_ma = is_num(ma_val) and close < ma_val
                pb_hit = drawdown_pct >= max_pb_pct

                if pb_hit or below_ma:
                    pb_reasons = []
                    if pb_hit:
                        pb_reasons.append(f"-{drawdown_pct:.1f}% pullback from peak ₹{new_peak} (limit -{max_pb_pct:.0f}%)")
                    if below_ma:
                        pb_reasons.append(f"closed below {ma_label} (₹{ma_val:.2f})")
                    action = f"📉 SELL — Post-3M Pullback ({days_held}d)"
                    reason = (
                        f"Held {days_held}d (&gt;3 months; peak +{peak_gain_pct:.1f}%) — "
                        + " &amp; ".join(pb_reasons)
                    )

            if action:
                triggers.append({
                    "symbol": sym,
                    "action": action,
                    "reason": reason,
                    "close": close,
                    "buy_price": buy_p,
                    "pnl_pct": round(pnl_pct, 1),
                    "days_held": days_held,
                })

        if triggers:
            user_blocks[uid] = format_final_portfolio_block(triggers)

    return user_blocks, portfolio_changed


def format_final_portfolio_block(triggers):
    lines = ["\n\n💼 <b>YOUR PORTFOLIO ACTION SIGNALS</b>"]
    for t in triggers:
        sign = "+" if t["pnl_pct"] >= 0 else ""
        lines.append(
            f"\n• <b>{html.escape(t['symbol'])}</b> — <b>{html.escape(t['action'])}</b>\n"
            f"  Close: <b>₹{t['close']}</b> | Buy: ₹{t['buy_price']} | "
            f"P&amp;L: <b>{sign}{t['pnl_pct']:.1f}%</b> ({t['days_held']}d)\n"
            f"  Reason: <i>{html.escape(t['reason'])}</i>\n"
            f"  <i>Send <code>/sold {html.escape(t['symbol'])} {t['close']}</code> after selling.</i>"
        )
    return "".join(lines)


def fetch_market_regime():
    """
    Fetches Nifty 50 (3M return, close, 20-EMA, 50-DMA) and India VIX in one
    TradingView call, with Yahoo Finance (^NSEI / ^INDIAVIX) fallback.
    Classifies the market into RISK-ON, CAUTION, or DEFENSIVE.
    """
    nifty_close = nifty_ema20 = nifty_sma50 = nifty_3m = vix = None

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
    1. Positive day close: Close > previous close (blocks gap-down crashes).
    2. Green candle: Close > Open (or flat upper-circuit lock above previous close).
    3. Upper-wick filter: Close sits in the top 30% of the daily High-Low range (>= 0.70).
    Returns (passed: bool, range_pos_pct: int, reason: str).
    """
    if not latest_candle:
        return False, 0, "missing OHLC data"

    o, h, l, c = latest_candle
    span = h - l

    if span <= 0:
        if prev_close is not None and c > prev_close:
            return True, 100, "upper-circuit lock"
        return False, 0, "flat/zero-range candle"

    range_pos = (c - l) / span
    range_pos_pct = int(round(range_pos * 100))

    if prev_close is not None and c <= prev_close:
        return (
            False,
            range_pos_pct,
            f"gap-down/flat close (C={c:.2f} <= Prev={prev_close:.2f})",
        )

    if REQUIRE_GREEN_CANDLE and c <= o:
        return False, range_pos_pct, f"red/doji candle (C={c:.2f} <= O={o:.2f})"

    if range_pos < MIN_CANDLE_RANGE_POS:
        return (
            False,
            range_pos_pct,
            f"long upper wick (pos={range_pos_pct}% < {int(MIN_CANDLE_RANGE_POS * 100)}%)",
        )

    return True, range_pos_pct, "ok"


def fetch_quarterly_profit_details(symbol, log_errors=True):
    """
    Fetches last 4 quarters of Net Income from Yahoo Finance fundamentals-timeseries
    and evaluates the 3Q profit consistency rule:
    - Any single quarter <= 0 fails immediately.
    - Exclude outlier quarters (> +40% above raw 4Q avg) to compute adjusted avg.
    - Latest 3 quarters must be > 0 and >= (adjusted average * 0.80).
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
        if log_errors:
            print(f"  [3Q fetch error] {symbol}: {last_err}")
        return {
            "ok": False,
            "quarters": [],
            "raw_avg": None,
            "adj_avg": None,
            "floor_val": None,
            "reason": "quarterly profit data unavailable",
        }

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
                    series_map[key] = sorted(pts.items())

    quarters_all = (
        series_map.get("quarterlyNetIncome")
        or series_map.get("quarterlyNetIncomeCommonStockholders")
        or []
    )
    if len(quarters_all) < 3:
        if log_errors:
            print(f"  [3Q skipped] {symbol}: fewer than 3 quarters found")
        return {
            "ok": False,
            "quarters": quarters_all,
            "raw_avg": None,
            "adj_avg": None,
            "floor_val": None,
            "reason": "fewer than 3 quarters available",
        }

    q_pairs = quarters_all[-4:] if len(quarters_all) >= 4 else quarters_all[-3:]
    q_vals = [v for _, v in q_pairs]

    raw_avg = sum(q_vals) / len(q_vals)
    if any(v <= 0 for v in q_vals):
        return {
            "ok": False,
            "quarters": q_pairs,
            "raw_avg": raw_avg,
            "adj_avg": None,
            "floor_val": None,
            "reason": "loss or zero profit in last 4Q",
        }

    outlier_cap = raw_avg * (1.0 + Q_OUTLIER_ABOVE_PCT / 100.0)
    normal_quarters = [v for v in q_vals if v <= outlier_cap]
    adj_avg = (sum(normal_quarters) / len(normal_quarters)) if normal_quarters else raw_avg
    floor_val = adj_avg * (1.0 - Q_MAX_DROP_PCT / 100.0)
    last_3 = q_vals[-3:]
    ok = all(v > 0 and v >= floor_val for v in last_3)
    return {
        "ok": ok,
        "quarters": q_pairs,
        "raw_avg": raw_avg,
        "adj_avg": adj_avg,
        "floor_val": floor_val,
        "reason": "consistent" if ok else f"recent Q >{int(Q_MAX_DROP_PCT)}% below adj avg",
    }


def check_quarterly_profit_consistency(symbol):
    return fetch_quarterly_profit_details(symbol, log_errors=True)["ok"]


def format_quarter_label(as_of_date):
    try:
        d = datetime.date.fromisoformat(as_of_date[:10])
        return d.strftime("%b'%y")
    except Exception:
        return (as_of_date or "?")[:7]


def format_crore_value(val_cr):
    if abs(val_cr) >= 100:
        return f"₹{val_cr:,.0f} Cr"
    return f"₹{val_cr:,.1f} Cr"


def format_profit_bar_chart(quarters):
    """Renders an inline Unicode monospace bar chart of quarterly Net Income in ₹ Cr."""
    if not quarters:
        return "<i>Quarterly profit history unavailable.</i>"

    q_cr = [(format_quarter_label(dt), val / 1e7) for dt, val in quarters]
    max_pos = max((v for _, v in q_cr if v > 0), default=0.0)
    width = 10
    lines = []
    for label, val_cr in q_cr:
        if val_cr <= 0:
            bar = "🔻 LOSS   "
        elif max_pos > 0:
            filled = max(1, int(round((val_cr / max_pos) * width)))
            bar = ("█" * filled) + ("░" * (width - filled))
        else:
            bar = "░" * width
        lines.append(f"{label:<6} {bar} {format_crore_value(val_cr)}")
    return "<pre>" + html.escape("\n".join(lines), quote=False) + "</pre>"


def _analysis_mode_for_time(dt_ist, last_bar_date):
    today_str = dt_ist.strftime("%Y-%m-%d")
    if dt_ist.weekday() < 5 and last_bar_date == today_str:
        mins = dt_ist.hour * 60 + dt_ist.minute
        if (9 * 60 + 15) <= mins < (15 * 60 + 30):
            return "intraday"
    return "final"


def evaluate_stock_analysis(row, dt_ist, sector_median, regime):
    """
    Evaluates all 12 screener checks (excluding Market Cap) for /analyze,
    returning a structured analysis dict with flagged stats, profit chart data, and verdict.
    """
    sym = row.get("name") or "?"
    desc = (row.get("description") or "").strip()
    sec = row.get("sector") or "Unknown"

    ni_fy = row.get("net_income_fy")
    ni_ttm = row.get("net_income_ttm")
    ebit = row.get("ebit_ttm")
    ebitda = row.get("ebitda_ttm")
    assets = row.get("total_assets_fq")
    curr_liab = row.get("total_current_liabilities_fq")
    roe = row.get("return_on_equity")
    de = row.get("debt_to_equity_fq")
    cfo = row.get("cash_f_operating_activities_ttm")
    if cfo is None:
        cfo = row.get("cash_f_operating_activities_fy")

    close = row.get("close")
    high_52w = row.get("price_52_week_high")
    ema20 = row.get("EMA20")
    sma50 = row.get("SMA50")
    sma200 = row.get("SMA200")
    rsi_14 = row.get("RSI")
    rsi_1w = row.get("RSI|1W")
    perf_3m = row.get("Perf.3M")

    # 1. ROCE %
    roce = None
    if is_num(ebit, assets, curr_liab) and (assets - curr_liab) > 0:
        roce = (ebit / (assets - curr_liab)) * 100.0
    if is_num(roce):
        roce_flag = "🟢" if roce > MIN_ROCE else ("🟡" if roce >= 10.0 else "🔴")
        roce_val = f"{roce:.1f}% (min &gt;{MIN_ROCE:.0f}%)"
    else:
        roce_flag, roce_val = "🔴", "N/A (min &gt;15%)"

    # 2. ROE %
    if is_num(roe):
        roe_flag = "🟢" if roe > MIN_ROE else ("🟡" if roe >= 10.0 else "🔴")
        roe_val = f"{roe:.1f}% (min &gt;{MIN_ROE:.0f}%)"
    else:
        roe_flag, roe_val = "🔴", "N/A (min &gt;15%)"

    # 3. CFO / EBITDA %
    cfo_ebitda = None
    if is_num(cfo, ebitda) and ebitda > 0:
        cfo_ebitda = (cfo / ebitda) * 100.0
    if is_num(cfo_ebitda):
        cfo_flag = "🟢" if cfo_ebitda > MIN_CFO_EBITDA else ("🟡" if cfo_ebitda >= 50.0 else "🔴")
        cfo_val = f"{cfo_ebitda:.1f}% (min &gt;{MIN_CFO_EBITDA:.0f}%)"
    else:
        cfo_flag, cfo_val = "🔴", "N/A (min &gt;70%)"

    # 4. Debt / Equity
    if is_num(de):
        de_flag = "🟢" if de < MAX_DEBT_EQ else ("🟡" if de <= 1.0 else "🔴")
        de_val = f"{de:.2f} (max &lt;{MAX_DEBT_EQ:.1f})"
    else:
        de_flag, de_val = "🔴", "N/A (max &lt;0.5)"

    # 5. Profits & 3Q Consistency
    q_details = fetch_quarterly_profit_details(sym, log_errors=False)
    q_pairs = q_details["quarters"]
    q_all_pos = len(q_pairs) >= 3 and all(v > 0 for _, v in q_pairs)
    fy_ttm_pos = is_num(ni_fy, ni_ttm) and ni_fy > 0 and ni_ttm > 0
    ttm_txt = format_crore_value(ni_ttm / 1e7) if is_num(ni_ttm) else "N/A"
    if fy_ttm_pos and q_details["ok"]:
        prof_flag = "🟢"
        prof_val = f"TTM {ttm_txt} | 3Q consistent"
    elif (fy_ttm_pos or (not is_num(ni_fy, ni_ttm))) and q_all_pos:
        prof_flag = "🟡"
        prof_val = f"TTM {ttm_txt} | {html.escape(q_details['reason'])}"
    else:
        prof_flag = "🔴"
        prof_val = f"TTM {ttm_txt} | {html.escape(q_details['reason'])}"

    # 6. 52W High Dist %
    dist_52w = ((close - high_52w) / high_52w) * 100.0 if is_num(close, high_52w) and high_52w > 0 else None
    if is_num(dist_52w):
        if DIST_52W_MIN <= dist_52w <= DIST_52W_MAX:
            h52_flag = "🟢"
        elif -12.0 <= dist_52w < DIST_52W_MIN:
            h52_flag = "🟡"
        else:
            h52_flag = "🔴"
        h52_val = f"{dist_52w:+.1f}% (ideal {DIST_52W_MIN:+.0f}% to {DIST_52W_MAX:+.0f}%)"
    else:
        h52_flag, h52_val = "🔴", "N/A"

    # 7. 50-DMA Dist %
    dist_50dma = ((close - sma50) / sma50) * 100.0 if is_num(close, sma50) and sma50 > 0 else None
    if is_num(dist_50dma):
        if DIST_50DMA_MIN <= dist_50dma <= DIST_50DMA_MAX:
            d50_flag = "🟢"
        elif (-3.0 <= dist_50dma < DIST_50DMA_MIN) or (DIST_50DMA_MAX < dist_50dma <= 15.0):
            d50_flag = "🟡"
        else:
            d50_flag = "🔴"
        d50_val = f"{dist_50dma:+.1f}% (ideal {DIST_50DMA_MIN:.0f}% to +{DIST_50DMA_MAX:.0f}%)"
    else:
        d50_flag, d50_val = "🔴", "N/A"

    # 8. Trend (20-EMA & 200-SMA)
    above_20 = (close > ema20) if is_num(close, ema20) else None
    above_200 = (close > sma200) if is_num(close, sma200) else None
    if above_20 is True and above_200 is True:
        trend_flag, trend_val = "🟢", "Above 20-EMA &amp; 200-SMA"
    elif above_20 is True or above_200 is True:
        t20 = "&gt;20EMA" if above_20 else "&lt;20EMA"
        t200 = "&gt;200SMA" if above_200 else "&lt;200SMA"
        trend_flag, trend_val = "🟡", f"{t20}, {t200}"
    else:
        trend_flag, trend_val = "🔴", "Below 20-EMA &amp; 200-SMA" if (above_20 is False or above_200 is False) else "N/A"

    # 9. Daily RSI (14D)
    if is_num(rsi_14):
        if RSI_DAILY_MIN <= rsi_14 <= RSI_DAILY_MAX:
            rsi_d_flag = "🟢"
        elif (45.0 <= rsi_14 < RSI_DAILY_MIN) or (RSI_DAILY_MAX < rsi_14 <= 75.0):
            rsi_d_flag = "🟡"
        else:
            rsi_d_flag = "🔴"
        rsi_d_val = f"{rsi_14:.1f} (ideal {RSI_DAILY_MIN:.0f}–{RSI_DAILY_MAX:.0f})"
    else:
        rsi_d_flag, rsi_d_val = "🔴", "N/A"

    # 10. Weekly RSI (1W)
    if is_num(rsi_1w):
        if rsi_1w < RSI_WEEKLY_MAX:
            rsi_w_flag = "🟢"
        elif rsi_1w <= 80.0:
            rsi_w_flag = "🟡"
        else:
            rsi_w_flag = "🔴"
        rsi_w_val = f"{rsi_1w:.1f} (max &lt;{RSI_WEEKLY_MAX:.0f})"
    else:
        rsi_w_flag, rsi_w_val = "🔴", "N/A"

    # 11. 3M Relative Strength (vs Sector Median & Nifty 50)
    sec_3m = sector_median.get(sec) if sector_median else None
    nifty_3m = regime.get("nifty_3m") if regime else None
    if is_num(perf_3m):
        beats_sec = (perf_3m > sec_3m) if is_num(sec_3m) else None
        beats_nifty = (perf_3m > nifty_3m) if is_num(nifty_3m) else None
        checks = [x for x in (beats_sec, beats_nifty) if x is not None]
        if checks and all(checks):
            rs_flag = "🟢"
        elif any(checks):
            rs_flag = "🟡"
        else:
            rs_flag = "🔴"
        sec_str = f"{sec_3m:+.1f}%" if is_num(sec_3m) else "N/A"
        nif_str = f"{nifty_3m:+.1f}%" if is_num(nifty_3m) else "N/A"
        rs_val = f"{perf_3m:+.1f}% (Sec {sec_str}, Nifty {nif_str})"
    else:
        rs_flag, rs_val = "🔴", "N/A"

    # 12. Volume & Breakout Candle Quality
    vol_flag = "🔴"
    vol_val = "Volume/candle data unavailable"
    try:
        vols, latest_candle, prev_close, last_bar_date, quote_dt_ist = fetch_yahoo_history(
            f"{sym}.NS", range_str="2mo"
        )
        if len(vols) >= 22:
            today_vol = vols[-1]
            avg_20d_vol = sum(vols[-21:-1]) / 20.0
            raw_vol_ratio = today_vol / avg_20d_vol if avg_20d_vol > 0 else 0.0
            vol_mode = _analysis_mode_for_time(dt_ist, last_bar_date)
            eff_vol_ratio, pace_vol_ratio = compute_volume_metrics(
                raw_vol_ratio, vol_mode, dt_ist, last_bar_date, quote_dt_ist
            )
            candle_ok, candle_pos_pct, candle_reason = check_breakout_candle_quality(
                latest_candle, prev_close
            )
            vol_txt = (
                f"{raw_vol_ratio:.2f}x (Pace {pace_vol_ratio:.2f}x)"
                if pace_vol_ratio is not None
                else f"{raw_vol_ratio:.2f}x"
            )
            candle_txt = f"Green {candle_pos_pct}% range" if candle_ok else html.escape(candle_reason)
            if eff_vol_ratio >= MIN_VOL_MULT and candle_ok:
                vol_flag = "🟢"
            elif (eff_vol_ratio >= FALLBACK_VOL_MULT and candle_ok) or (eff_vol_ratio >= MIN_VOL_MULT):
                vol_flag = "🟡"
            else:
                vol_flag = "🔴"
            vol_val = f"{vol_txt} | {candle_txt}"
        else:
            vol_val = "Fewer than 22 volume sessions"
    except Exception:
        pass

    stats = [
        {"flag": roce_flag, "name": "ROCE", "value": roce_val},
        {"flag": roe_flag, "name": "ROE", "value": roe_val},
        {"flag": cfo_flag, "name": "CFO / EBITDA", "value": cfo_val},
        {"flag": de_flag, "name": "Debt / Equity", "value": de_val},
        {"flag": prof_flag, "name": "Profits &amp; 3Q", "value": prof_val},
        {"flag": h52_flag, "name": "52W High Dist", "value": h52_val},
        {"flag": d50_flag, "name": "50-DMA Dist", "value": d50_val},
        {"flag": trend_flag, "name": "Trend (20EMA/200SMA)", "value": trend_val},
        {"flag": rsi_d_flag, "name": "Daily RSI (14D)", "value": rsi_d_val},
        {"flag": rsi_w_flag, "name": "Weekly RSI (1W)", "value": rsi_w_val},
        {"flag": rs_flag, "name": "3M Rel. Strength", "value": rs_val},
        {"flag": vol_flag, "name": "Volume &amp; Candle", "value": vol_val},
    ]

    verdict, verdict_reason = compute_analysis_verdict(stats, regime)
    return {
        "symbol": sym,
        "description": desc,
        "sector": sec,
        "close": close,
        "earnings_warn": get_earnings_warning(row.get("earnings_release_next_date"), dt_ist),
        "stats": stats,
        "quarters": q_pairs,
        "verdict": verdict,
        "verdict_reason": verdict_reason,
    }


def compute_analysis_verdict(stats, regime):
    """
    Rule-based Final Verdict aligned with the screener:
    - INVEST: Core fundamentals/profits (0..4) all green, trend/RS/momentum (5..10) have no red,
              volume/candle (11) is green (1.5x+ & green top-30% candle), and VIX <= 22.
    - WATCH: Core quality has no red, long-term trend & RS are not red, waiting on volume/entry/VIX.
    - DO NOT INVEST: Core fundamentals/profits fail, broken trend, or weak relative strength.
    """
    fund_flags = [s["flag"] for s in stats[:5]]
    tech_flags = [s["flag"] for s in stats[5:11]]
    vol_flag = stats[11]["flag"]
    vix = (regime or {}).get("vix")
    vix_defensive = is_num(vix) and vix > VIX_DEFENSIVE_LEVEL

    if "🔴" in fund_flags:
        failed = [s["name"] for s in stats[:5] if s["flag"] == "🔴"]
        return "🔴 DO NOT INVEST", f"Core fundamental/profit check failed ({', '.join(failed)})."

    if stats[7]["flag"] == "🔴" or stats[6]["flag"] == "🔴" or stats[10]["flag"] == "🔴":
        failed = [s["name"] for s in (stats[6], stats[7], stats[10]) if s["flag"] == "🔴"]
        return "🔴 DO NOT INVEST", f"Trend or relative strength is broken ({', '.join(failed)})."

    if all(f == "🟢" for f in fund_flags) and "🔴" not in tech_flags and vol_flag == "🟢" and not vix_defensive:
        return "🟢 INVEST", "Fundamentals, 3Q profits, trend, relative strength, and 1.5x+ breakout volume all align."

    if "🔴" not in tech_flags or sum(1 for s in stats if s["flag"] != "🔴") >= 9:
        reasons = []
        if vol_flag != "🟢":
            reasons.append("awaiting 1.5x+ green breakout volume")
        if vix_defensive:
            reasons.append(f"India VIX is defensive ({vix:.1f} &gt; {VIX_DEFENSIVE_LEVEL:.0f})")
        for s in stats[5:11]:
            if s["flag"] != "🟢":
                reasons.append(f"{s['name']} not ideal")
        if not reasons:
            reasons.append("one or more borderline fundamental metrics")
        return "🟡 WATCH", "Quality &amp; structure look decent, but hold off: " + "; ".join(reasons[:3]) + "."

    return "🔴 DO NOT INVEST", "Too many technical/momentum checks are out of range right now."


def build_stock_analysis_message(row, dt_ist, sector_median, regime):
    analysis = evaluate_stock_analysis(row, dt_ist, sector_median, regime)
    sym = html.escape(analysis["symbol"])
    desc = html.escape(analysis["description"])
    sec = html.escape(analysis["sector"])
    price_str = f"₹{analysis['close']:,.2f}" if is_num(analysis["close"]) else "N/A"
    title = f"🔬 <b>{sym}</b>" + (f" — {desc}" if desc else "")

    lines = [
        title,
        f"Price: <b>{price_str}</b> | Sector: <i>{sec}</i>",
        "",
        "<b>12-Point Technical &amp; Fundamental Check:</b>",
    ]
    for idx, s in enumerate(analysis["stats"], 1):
        lines.append(f"{s['flag']} <b>{idx}. {s['name']}:</b> {s['value']}")

    lines.append("")
    lines.append("<b>Quarterly Net Profit Trend (₹ Cr):</b>")
    lines.append(format_profit_bar_chart(analysis["quarters"]))

    if analysis["earnings_warn"]:
        lines.append(f"⚠️ <b>Gap-Risk Notice:</b> {html.escape(analysis['earnings_warn'])}")
    if regime and regime.get("html_line"):
        lines.append(regime["html_line"])

    green_cnt = sum(1 for s in analysis["stats"] if s["flag"] == "🟢")
    yellow_cnt = sum(1 for s in analysis["stats"] if s["flag"] == "🟡")
    red_cnt = sum(1 for s in analysis["stats"] if s["flag"] == "🔴")
    lines.append("")
    lines.append(
        f"<b>Final Verdict: {analysis['verdict']}</b> ({green_cnt}🟢 / {yellow_cnt}🟡 / {red_cnt}🔴)\n"
        f"{analysis['verdict_reason']}"
    )
    return "\n".join(lines)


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


def send_dummy_full_test(dt_ist, time_str):
    """
    Tests ALL features (Intraday Breakout + Emergency Sell + Final Verdict Portfolio Exits + Commands)
    sending strictly to owner TELEGRAM_CHAT_ID without modifying daily_state.json or portfolio.json.
    """
    today_str = dt_ist.strftime("%Y-%m-%d")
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
    dummy_emergencies = [
        {
            "symbol": "TESTCRASH",
            "price": 1125.00,
            "buy_price": 1278.80,
            "stop_loss": 1200.00,
            "emerg_level": 1140.00,
            "pnl_pct": -12.0,
            "below_sl_pct": -6.2,
        }
    ]

    # Test Message 1: Intraday Breakout + Intraday Emergency Sell
    msg_intraday = (
        f"🧪 <b>[TEST 1/2] NSE Intraday Breakout + Emergency Alert</b> ({time_str})\n"
        f"<i>Dummy preview only — live cache &amp; portfolio.json were NOT modified.</i>\n"
        f"Nifty 50 3M Return: <b>10.5%</b>\n"
        f"Regime: <b>🟢 RISK-ON</b> | Nifty &gt; 20EMA &amp; 50DMA | VIX: 13.8\n\n"
        f"🚀 <b>PRIORITY 1: Breakout Picks (Vol/Pace ≥ {MIN_VOL_MULT}x)</b> [{len(dummy_p1)}]"
        f"{format_stock_lines(dummy_p1, upgraded_symbols={'TESTSMALL1'})}\n\n"
        f"👀 <b>PRIORITY 2: Coiled Watchlist (Vol/Pace {FALLBACK_VOL_MULT}x – {MIN_VOL_MULT - 0.01:.2f}x)</b> [{len(dummy_p2)}]"
        f"{format_stock_lines(dummy_p2)}\n"
        f"{format_intraday_emergency_block(dummy_emergencies)}"
    )
    send_telegram(msg_intraday)

    # Test Message 2: Final Day Verdict + All 4 Portfolio Exit Signals
    dummy_final_triggers = [
        {
            "symbol": "TESTCRASH",
            "action": "🚨 EMERGENCY SELL",
            "reason": "Closed -6.2% below SL ₹1200.0",
            "close": 1125.0,
            "buy_price": 1278.8,
            "pnl_pct": -12.0,
            "days_held": 18,
        },
        {
            "symbol": "TESTWINNER",
            "action": "💰 SELL — Lock Profit",
            "reason": "Pullback hit trailing SL ₹1656.0 (Peak: ₹1800.0, +20.0%)",
            "close": 1648.5,
            "buy_price": 1500.0,
            "pnl_pct": 9.9,
            "days_held": 46,
        },
        {
            "symbol": "TESTSTOP",
            "action": "🛑 SELL — Stop-Loss Hit",
            "reason": "Closed at/below SL ₹465.0 (20EMA (-7.0%))",
            "close": 462.2,
            "buy_price": 500.0,
            "pnl_pct": -7.6,
            "days_held": 11,
        },
        {
            "symbol": "TESTSWING",
            "action": "🗓️ 3-MONTH REVIEW (91d)",
            "reason": "Target horizon reached (above 20EMA, above 50DMA; Peak +28.4%)",
            "close": 2480.0,
            "buy_price": 2000.0,
            "pnl_pct": 24.0,
            "days_held": 91,
        },
    ]

    msg_final = (
        f"🧪 <b>[TEST 2/2] NSE Final Day Verdict + Portfolio Exits</b> ({today_str} • {time_str})\n"
        f"Nifty 50 3M Return: <b>10.5%</b>\n"
        f"Regime: <b>🟢 RISK-ON</b> | Nifty &gt; 20EMA &amp; 50DMA | VIX: 13.8\n\n"
        f"🚀 <b>PRIORITY 1: Breakout Picks (Vol ≥ {MIN_VOL_MULT}x)</b> [1]"
        f"{format_stock_lines([dummy_p1[0]])}"
        f"{format_final_portfolio_block(dummy_final_triggers)}\n\n"
        f"💬 <i>To test live commands now, message <code>/bought RELIANCE 1278.80</code> or "
        f"<code>/holdings</code> in Telegram and run workflow mode <code>sync_commands</code>.</i>"
    )
    send_telegram(msg_final)
    print("Full dummy test sequence (2 messages) sent to owner successfully.")


def fetch_high_gmp_mainboard_ipos():
    """
    Checks live Mainboard IPOs (Open or Upcoming) with GMP > 15%.
    Combines gmptoday.in's public JSON API and ipomarket.in's Mainboard GMP table.
    """
    found = {}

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

    # One-click full visual test (owner only; no cache/portfolio edits)
    if mode == "test_intraday":
        print(f"[{time_str}] Mode: TEST_INTRADAY | Sending full feature test to owner...")
        send_dummy_full_test(dt, time_str)
        return

    # Load multi-user portfolio and process any unread Telegram commands immediately
    portfolio = load_portfolio()
    portfolio_changed = process_telegram_commands(portfolio, dt)
    if portfolio_changed or not os.path.exists(PORTFOLIO_FILE):
        save_portfolio(portfolio)
        portfolio_changed = False

    if mode == "sync_commands":
        print(f"[{time_str}] Mode: SYNC_COMMANDS | Processed Telegram commands and exited.")
        return

    if mode == "auto":
        mode = "final" if (dt.hour > 15 or (dt.hour == 15 and dt.minute >= 30)) else "intraday"

    # Guard against 9:00 AM / 3:45 PM edge ticks from a generic 9-15 hourly cron
    if mode == "intraday" and not bypass_hours:
        mins_since_midnight = dt.hour * 60 + dt.minute
        if mins_since_midnight < (9 * 60 + 15) or mins_since_midnight > (15 * 60 + 30):
            print(f"[{time_str}] Outside NSE market hours (09:15–15:30 IST). Exiting silently.")
            return

    active_user_ids = get_active_user_ids(portfolio)
    print(
        f"[{time_str}] Mode: {mode.upper()} | Active Users: {len(active_user_ids)} | "
        f"1/4 Fetching NSE ₹{MIN_MCAP_CR:,} Cr+ universe..."
    )
    universe = fetch_tv_universe()
    sector_median = compute_sector_medians(universe)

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

            if mode == "intraday" and eff_vol_ratio < FALLBACK_VOL_MULT:
                print(f"  [Below Vol] {sym}: {vol_log} < {FALLBACK_VOL_MULT}x")
                continue

            candle_ok, candle_pos_pct, candle_reason = check_breakout_candle_quality(
                latest_candle, prev_close
            )
            if eff_vol_ratio >= FALLBACK_VOL_MULT and not candle_ok:
                print(f"  [Failed Candle] {sym} ({vol_log}): {candle_reason}")
                continue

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
    alerted = state["alerted"]

    # ================= MODE 1: INTRADAY 15-MIN ALERT =================
    if mode == "intraday":
        new_p1, new_p2 = [], []
        upgraded = set()

        for row in p1_rows:
            sym = row["Symbol"]
            prev_rank = alerted.get(sym, 0)
            if prev_rank < 2:
                if prev_rank == 1:
                    upgraded.add(sym)
                alerted[sym] = 2
                new_p1.append(row)

        for row in p2_rows:
            sym = row["Symbol"]
            prev_rank = alerted.get(sym, 0)
            if prev_rank < 1:
                alerted[sym] = 1
                new_p2.append(row)

        # Live-price-only emergency check across all users' holdings
        user_emergencies = evaluate_intraday_emergencies(portfolio, state)
        save_daily_state(state)

        has_breakouts = bool(new_p1 or new_p2)
        if not has_breakouts and not user_emergencies:
            print("4/4 Intraday: No new >=1.0x entries, priority upgrades, or portfolio emergencies. Staying silent.")
            return

        breakout_body = ""
        if has_breakouts:
            parts = [
                f"⚡ <b>NSE Intraday Breakout Alert</b> ({time_str})",
                f"Nifty 50 3M Return: <b>{nifty_3m:.1f}%</b>",
                regime_html,
            ]
            if new_p1:
                parts.append(
                    f"\n🚀 <b>PRIORITY 1: Breakout Picks (Vol/Pace ≥ {MIN_VOL_MULT}x)</b> [{len(new_p1)}]"
                    f"{format_stock_lines(new_p1, upgraded)}"
                )
            if new_p2:
                parts.append(
                    f"\n👀 <b>PRIORITY 2: Coiled Watchlist (Vol/Pace {FALLBACK_VOL_MULT}x – {MIN_VOL_MULT - 0.01:.2f}x)</b> [{len(new_p2)}]"
                    f"{format_stock_lines(new_p2)}"
                )
            breakout_body = "\n".join(parts)

        for uid in active_user_ids:
            emerg_list = user_emergencies.get(uid)
            if has_breakouts and emerg_list:
                combined = f"{breakout_body}\n{format_intraday_emergency_block(emerg_list)}"
                send_telegram(combined, chat_id=uid)
            elif has_breakouts:
                send_telegram(breakout_body, chat_id=uid)
            elif emerg_list:
                solo_emerg = (
                    f"⚡ <b>NSE Intraday Portfolio Alert</b> ({time_str})"
                    f"{format_intraday_emergency_block(emerg_list)}"
                )
                send_telegram(solo_emerg, chat_id=uid)
        return

    # ================= MODE 2: 3:35 PM FINAL VERDICT =================
    save_daily_state(state)

    if p1_rows or p2_rows:
        verdict_base = (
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
        verdict_base = (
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
        verdict_base = (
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

    # Full daily stats check for all active users' holdings (updates peaks & trailing SL)
    user_exit_blocks, holdings_updated = evaluate_final_holdings(portfolio, dt)
    if holdings_updated:
        save_portfolio(portfolio)

    # Message 1: Final Day Verdict (personalized per user if any portfolio exit triggers fired)
    for uid in active_user_ids:
        personal_msg = verdict_base + user_exit_blocks.get(uid, "")
        send_telegram(personal_msg, chat_id=uid)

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
        broadcast_telegram("\n".join(ipo_lines), active_user_ids)
    else:
        print("No Mainboard IPOs with GMP > 15% today; skipping IPO message.")

    # Message 3: Daily Stock Market & Investing Quote (always sent last)
    quote_text, quote_author = get_daily_quote(dt)
    quote_msg = (
        f"💡 <b>Daily Market Wisdom</b>\n\n"
        f"<i>“{html.escape(quote_text)}”</i>\n"
        f"— <b>{html.escape(quote_author)}</b>"
    )
    broadcast_telegram(quote_msg, active_user_ids)
    print("4/4 Final verdict sequence completed.")


if __name__ == "__main__":
    try:
        run_screener()
    except Exception as e:
        send_telegram(f"❌ <b>NSE Screener Error:</b>\n<code>{html.escape(str(e))}</code>")
        raise
        
