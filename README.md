Hola amigos gais... welcome to **`NSE_daily_Scanner`**, the Python script that stays locked in on Dalal Street so you can touch grass instead of getting emotionally abused by 5-minute red candles. 📈😭

> *Zero external pip installs. Pure Python stdlib (`1,900+` lines of raw `urllib`, caffeine, and zero `requirements.txt` aura). Runs on GitHub Actions, slides into your Telegram DMs like a toxic ex, and refuses to let you buy mid stocks.* 💀

---

### 🔍 The Daily Stock Vibe Check (No Delulu Allowed)

Every market day (9:15 AM – 3:30 PM IST, unless you flip `bypass_hours` for 2 AM *"let me backtest one more thing"* crashout behavior), **`nse_screener.py`** puts the entire ₹5,000 Cr+ NSE universe through a ruthless side-eye:

- **Broke-Boy Detector (Fundamentals):** If a company doesn't have `ROCE ≥ 15%`, `ROE ≥ 15%`, `CFO/EBITDA ≥ 70%`, and `Debt/Equity ≤ 0.5`, it gets left on read immediately. 💅
- **No One-Hit Wonders:** Checks quarterly profits so some random operator pump-and-dump with one lucky quarter doesn't catfish your portfolio. 🚩
- **Pure Aura & Momentum:** Only speaks to stocks flexing near their 52-week high (`-5%` to `+5%`), chilling above their 50-DMA, and mogging their sector's 3-month relative strength. 🤫🧏‍♂️
- **RSI Gatekeeping:** Must be in the sweet spot—if it's already overbought and cooked (`RSI > 68` daily or `> 75` weekly), this bot says *"bro you're late"* and moves on. 📉
- **Volume & Candle Police:** Needs `1.5x+` breakout volume and a fat green candle closing in the top 30% of the day's range—anything weaker gets exiled to the coiled watchlist or straight-up ghosted. 👻
- **India VIX Mood Ring:** Checks if VIX is peaceful or full mental-breakdown mode (`> 18` caution, `> 22` defensive), and snitches if earnings are within 7 days so you don't wake up to a `-12%` gap-down jumpscare. ⚡
- **IPO GMP Sniffer:** Peeks at grey-market premiums and pings you when a mainboard IPO has `> 15%` listing-gain rizz. 💸
- **3:35 PM Unc Wisdom:** Drops the Final Day Verdict, exports `nse_screener_picks.csv`, and ends with a Buffett/Munger/Graham quote like a rich finance unc lecturing you at a wedding. 🧓✨

---

### 🤖 Your Telegram Portfolio Babysitter

Because *"I'll exit with discipline"* is the biggest cap in human history, the bot tracks your trades in `portfolio.json` and stops you from becoming a permanent bagholder:

- `/bought RELIANCE 1278.80` — Tells the bot you cooked; it auto-calculates your 20-EMA stop-loss (`-5%` to `-8%`) before you can say *"long-term investor."* 🤡
- `/sl RELIANCE 1240` — Manually move your stop-loss when you think you have main-character market intuition. 🧠
- `/holdings` — Live P&L reality check + days held (spoiler: green = *"we're so back"*, red = *"it's so over"*). 📊
- `/sold RELIANCE 1350` — Actually secured the bag instead of screenshotting unrealized gains. Ate and left no crumbs. 💰
- `/analyze RELIANCE` (or `/analyse`) — Instant 12-point stock vibe check (🟢/🟡/🔴 flags, no market-cap spoilers), quarterly profit bar chart, and an `INVEST / WATCH / DO NOT INVEST` verdict before you FOMO buy. 🔬
- `/start` / `/stop` / `/help` — Subscribe to the chaos, mute the bot when you're in denial, or read the manual. 🙈

**Anti-Bagholder Tech (Built for Emotional Damage Prevention):**
- **+10% Profit?** Auto-moves your SL to breakeven—congrats, you're officially in your risk-free era. 🛡️
- **+15% Profit?** Trails your gains (`-8%` from peak or `< 20-EMA`) so a generational win doesn't turn into a tragedy. 📉🚫
- **5%+ Below SL Intraday?** Spams emergency alerts every 15 minutes until you stop coping and hit sell. 🚨
- **Held 90+ Days?** Lets winners keep riding past 3 months—only tells you to sell if a profit-scaled pullback hits. 📉💔

---

### ⚙️ How This Thing Runs

Triggered via `.github/workflows/daily_screener.yml` (`workflow_dispatch`) with modes:  
`auto` · `intraday` · `final` · `test_intraday` · `sync_commands` 

*(Running on Python `3.12` and Node `24` GitHub Actions—zero deprecated runtime L's taken around here.)* 🏆

---

*Disclaimer: Literally just a Python script, not SEBI-registered financial advice. If Nifty tanks, that's a Nifty skill issue—don't blame Soham bhai.* ✌️🗿
