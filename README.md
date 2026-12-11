Hola amigos gais... welcome to **`NSE_daily_Scanner`** — the Python script that stays locked in on Dalal Street so you don't have to stare at TradingView charts all day instead of touching grass. 📈✨

> *Zero external pip installs. Pure Python standard library (`1,900+` lines of raw `urllib` and determination). Runs on GitHub Actions, slides into your Telegram DMs, and refuses to let you hold delulu stocks.*

---

### What's the vibe here? (What it actually does)

Basically, **`nse_screener.py`** wakes up, checks if NSE is open (9:15 AM – 3:30 PM IST, unless you flip `bypass_hours` for midnight backtesting behavior), and puts the entire ₹5,000 Cr+ Indian stock market through a ruthless vibe check:

- **No Broke-Boy Fundamentals Allowed:** Demands `ROCE ≥ 15%`, `ROE ≥ 15%`, `CFO/EBITDA ≥ 70%`, `Debt/Equity ≤ 0.5`, and checks quarterly earnings so no sneaky one-quarter pump-and-dump sneaks into your watchlist.
- **Aura & Momentum Check:** Only talks to stocks chilling near their 52-week high (`-5%` to `+5%`), riding above their 50-DMA, beating their sector's 3-month relative strength, and flexing an RSI in the sweet spot (not already cooked/overbought).
- **Volume & Candle Police:** If the stock isn't printing a green candle closing in the top 30% of its daily range with real breakout volume (`1.5x+`), it gets demoted to the "coiled watchlist" or straight-up ghosted.
- **India VIX Mood Ring:** Checks if India VIX is chill or full-panic mode (`> 18` caution, `> 22` defensive), plus warns you if earnings are within 7 days so you don't get gap-down jumpscared.
- **IPO GMP Sniffer:** Peeks at grey-market premiums and pings you when a mainboard IPO has `> 15%` GMP energy.
- **Daily Wisdom Drop:** Ends the 3:35 PM final verdict by quoting Buffett, Munger, or Graham like a wise finance unc.

---

### Your Telegram Portfolio Babysitter

Because discipline is hard when you're down bad, the bot tracks your swing trades in `portfolio.json` and auto-manages your risk:

- `/bought RELIANCE 1278.80` — Logs your entry and auto-sets an initial stop-loss off the 20-EMA (clamped `-5%` to `-8%`).
- `/sl RELIANCE 1240` — Manually tweak your stop-loss when you think you know better.
- `/holdings` — Live P&L reality check + days held.
- `/sold RELIANCE 1350` — Secure the bag and close the trade.
- `/start` / `/stop` / `/help` — Opt in, mute the noise, or read the manual.

**Built-in anti-bagholder tech:**
- Hits **+10% profit?** Moves SL to breakeven automatically (free trade era).
- Hits **+15% profit?** Trails your gains (`-8%` from peak or `< 20-EMA`) so green trades don't turn into trauma.
- **5%+ below SL intraday?** Spams an emergency alert every 15 minutes until you lock in.
- **Held 90+ days?** Gently asks why you're still married to a 2–3 month swing trade.

---

### How it runs

Triggered via `.github/workflows/daily_screener.yml` (`workflow_dispatch`) with modes:
`auto` · `intraday` · `final` · `test_intraday` · `sync_commands`

*(Powered by GitHub Actions on Node 24—no deprecated runtime drama here—and pure Python `3.12`.)*

---

*Not financial advice, obviously. If a stock tanks, blame Nifty, not the repo.* ✌️
