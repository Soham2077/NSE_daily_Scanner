import csv
import html
import json
import os
import statistics
import urllib.parse
import urllib.request

# ================= CONFIG (Tweak thresholds here) =================
MIN_MCAP_CR        = 10_000   # ₹10,000 Cr+ (~Large & Mid Cap; use 20_000 for stricter)
MIN_ROCE           = 15.0     # % (change to 20.0 for stricter)
MIN_ROE            = 15.0     # % (change to 20.0 for stricter)
MIN_CFO_EBITDA     = 70.0     # % (change to 80.0 for stricter)
MAX_DEBT_EQ        = 0.5      # Ratio (0.5 = 50%)
DIST_52W_MIN       = -5.0     # % from 52-week high
DIST_52W_MAX       = 5.0      # % from 52-week high
DIST_50DMA_MIN     = 0.0      # % above 50-DMA
DIST_50DMA_MAX     = 10.0     # % above 50-DMA
RSI_DAILY_MIN      = 50.0
RSI_DAILY_MAX      = 68.0
RSI_WEEKLY_MAX     = 75.0
MIN_VOL_MULT       = 1.5      # Priority 1: Breakout volume target (1.5x+)
FALLBACK_VOL_MULT  = 1.0      # Priority 2: Coiled volume watchlist (1.0x to 1.49x)
WATCHLIST_VOL_MULT = 0.0      # Priority 3: Low-volume fallback if P1 & P2 are both empty
# ==================================================================

HEADERS = {"User-Agent": "Mozilla/5.0"}

FIELDS = [
    "name", "sector", "close", "volume", "market_cap_basic",
    "EMA20", "SMA50", "SMA200", "RSI", "RSI|1W",
    "price_52_week_high", "Perf.3M",
    "net_income_fy", "net_income_ttm",
    "return_on_equity", "debt_to_equity_fq",
    "ebit_ttm", "ebitda_ttm",
    "cash_f_operating_activities_ttm", "cash_f_operating_activities_fy",
    "total_assets_fq", "total_current_liabilities_fq",
]


def is_num(*values):
    return all(isinstance(v, (int, float)) for v in values)


def send_telegram(html_message):
    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        print("Telegram credentials not set; skipping phone notification.")
        return

    api_url = f"https://api.telegram.org/bot{token}/sendMessage"
    lines = html_message.split("\n")
    chunks, current = [], ""

    # Keep each message safely under Telegram's 4,096-character limit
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
        "range": [0, 1000],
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


def fetch_yahoo_history(symbol, range_str="2mo"):
    encoded = urllib.parse.quote(symbol)
    url = f"https://query1.finance.yahoo.com/v8/finance/chart/{encoded}?range={range_str}&interval=1d"
    req = urllib.request.Request(url, headers=HEADERS)
    with urllib.request.urlopen(req, timeout=15) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    quote = data["chart"]["result"][0]["indicators"]["quote"][0]
    closes = [c for c in quote.get("close", []) if c is not None]
    volumes = [v for v in quote.get("volume", []) if v is not None]
    return closes, volumes


def format_stock_lines(rows):
    if not rows:
        return "\n• <i>None today</i>"
    lines = []
    for r in rows:
        sym = html.escape(r["Symbol"])
        sec = html.escape(r["Sector"])
        lines.append(
            f"\n• <b>{sym}</b> (₹{r['Price']}) — <i>{sec}</i>\n"
            f"  Vol: <b>{r['Vol_vs_20D']}x</b> | 52W: {r['52W_Dist%']}% | 50DMA: +{r['50DMA%']}%\n"
            f"  RSI(D/W): {r['RSI_14D']}/{r['RSI_W']} | ROCE: {r['ROCE%']}% | 3M: +{r['3M_Ret%']}%"
        )
    return "".join(lines)


def run_screener():
    print("1/3 Fetching NSE Large & Mid-cap universe...")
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

    print(f"2/3 {len(shortlist)} stocks passed initial checks. Checking Nifty RS + 20D volume...")
    if not shortlist:
        send_telegram(
            "📊 <b>NSE Daily Screener Report</b>\n\n"
            "⚠️ <b>Market Advisory:</b> No high-conviction entry points are available today. "
            "Zero stocks met the baseline fundamental, trend, and sector relative strength criteria."
        )
        return

    nifty_closes, _ = fetch_yahoo_history("^NSEI", range_str="4mo")
    lookback_idx = -63 if len(nifty_closes) >= 63 else 0
    nifty_3m = ((nifty_closes[-1] / nifty_closes[lookback_idx]) - 1) * 100

    p1_rows, p2_rows, p3_rows = [], [], []
    for r in shortlist:
        if r["Perf.3M"] <= nifty_3m:
            continue
        sym = r["name"]
        try:
            _, vols = fetch_yahoo_history(f"{sym}.NS", range_str="2mo")
            if len(vols) < 22:
                continue

            today_vol = vols[-1]
            avg_20d_vol = sum(vols[-21:-1]) / 20
            vol_ratio = today_vol / avg_20d_vol if avg_20d_vol > 0 else 0

            entry = {
                "Priority": "",
                "Symbol": sym,
                "Sector": r.get("sector") or "Unknown",
                "Price": round(r["close"], 2),
                "MCap(Cr)": int(round(r["market_cap_basic"] / 1e7, 0)),
                "ROCE%": round(r["_roce"], 1),
                "ROE%": round(r["return_on_equity"], 1),
                "CFO/EBITDA%": round(r["_cfo_ebitda"], 1),
                "D/E": round(r["debt_to_equity_fq"], 2),
                "52W_Dist%": round(r["_dist_52w"], 2),
                "50DMA%": round(r["_dist_50dma"], 2),
                "RSI_14D": round(r["RSI"], 1),
                "RSI_W": round(r["RSI|1W"], 1),
                "Vol_vs_20D": round(vol_ratio, 2),
                "3M_Ret%": round(r["Perf.3M"], 1),
                "Nifty_3M%": round(nifty_3m, 1),
            }

            if vol_ratio >= MIN_VOL_MULT:
                entry["Priority"] = f"P1 ({MIN_VOL_MULT}x+)"
                p1_rows.append(entry)
            elif vol_ratio >= FALLBACK_VOL_MULT:
                entry["Priority"] = f"P2 ({FALLBACK_VOL_MULT}x-{MIN_VOL_MULT}x)"
                p2_rows.append(entry)
            elif vol_ratio >= WATCHLIST_VOL_MULT:
                entry["Priority"] = f"P3 ({WATCHLIST_VOL_MULT}x+)"
                p3_rows.append(entry)
        except Exception:
            continue

    p1_rows.sort(key=lambda x: x["Vol_vs_20D"], reverse=True)
    p2_rows.sort(key=lambda x: x["Vol_vs_20D"], reverse=True)
    p3_rows.sort(key=lambda x: x["Vol_vs_20D"], reverse=True)

    print(
        f"3/3 Done! Nifty 50 3M Return: {nifty_3m:.1f}% | "
        f"P1: {len(p1_rows)}, P2: {len(p2_rows)}, P3: {len(p3_rows)}"
    )

    if p1_rows or p2_rows:
        msg = (
            f"📊 <b>NSE Daily Screener Report</b>\n"
            f"Nifty 50 3M Return: <b>{nifty_3m:.1f}%</b>\n\n"
            f"🚀 <b>PRIORITY 1: Breakout Picks (Vol ≥ {MIN_VOL_MULT}x)</b> [{len(p1_rows)}]"
            f"{format_stock_lines(p1_rows)}\n\n"
            f"👀 <b>PRIORITY 2: Coiled Watchlist (Vol {FALLBACK_VOL_MULT}x – {MIN_VOL_MULT - 0.01:.2f}x)</b> [{len(p2_rows)}]"
            f"{format_stock_lines(p2_rows)}"
        )
        export_rows = p1_rows + p2_rows
    elif p3_rows:
        msg = (
            f"📊 <b>NSE Daily Screener Report</b>\n"
            f"Nifty 50 3M Return: <b>{nifty_3m:.1f}%</b>\n\n"
            f"⚠️ <b>Market Advisory:</b> No high-conviction entry points with institutional volume "
            f"confirmation (≥ {FALLBACK_VOL_MULT}x) are present today. Capital preservation is advised; "
            f"avoid initiating positions without volume expansion.\n\n"
            f"📋 <b>PRIORITY 3: Low-Volume Watchlist (Vol ≥ {WATCHLIST_VOL_MULT}x)</b> [{len(p3_rows)}]\n"
            f"<i>Passed all 11 fundamental, trend &amp; RS criteria — monitor for future breakout volume:</i>"
            f"{format_stock_lines(p3_rows)}"
        )
        export_rows = p3_rows
    else:
        send_telegram(
            f"📊 <b>NSE Daily Screener Report</b>\n"
            f"Nifty 50 3M Return: <b>{nifty_3m:.1f}%</b>\n\n"
            f"⚠️ <b>Market Advisory:</b> No high-conviction entry points are available today. "
            f"Zero stocks met the baseline fundamental, trend, and relative strength criteria."
        )
        return

    with open("nse_screener_picks.csv", "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=list(export_rows[0].keys()))
        writer.writeheader()
        writer.writerows(export_rows)

    send_telegram(msg)


if __name__ == "__main__":
    run_screener()
