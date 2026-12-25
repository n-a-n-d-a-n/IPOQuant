<div align="center">

# IPOQuant v3.0

**A modular terminal, web dashboard, and Telegram workspace for Zerodha Kite, intraday trading & Indian IPO research.**

*Free Kite CLI WebSocket ticks, intraday charts, technical indicators, option chains, IPO GMP backtesting, allotment odds, FIFO tax analysis, and strictly guarded dry-run order execution.*

![Python](https://img.shields.io/badge/Python-3.12%2B-3776AB?logo=python&logoColor=white)
![Platform](https://img.shields.io/badge/Platform-Windows%20PowerShell-0078D4?logo=windows&logoColor=white)
![Tests](https://img.shields.io/badge/Tests-15%20passing-22c55e)
![Safety](https://img.shields.io/badge/Orders-DRY--RUN%20by%20default-f59e0b)
![Data](https://img.shields.io/badge/IPO%20Data-gmptoday.in%20(CC%20BY%204.0)-38bdf8)

</div>

---

## Preview

<p align="center">
  <img src="docs/terminal-preview.svg" alt="IPOQuant Terminal Preview — intraday chart and live WebSocket ticker" width="100%" />
</p>

---

## Table of Contents

- [Why IPOQuant?](#why-ipoquant)
- [Version History / Changelog](#version-history--changelog)
- [Architecture](#architecture)
- [Guarded Order Safety Flow](#guarded-order-safety-flow)
- [Intraday Toolkit (v3.0 Preview)](#intraday-toolkit-v30-preview)
- [Live IPO Backtest Charts](#live-ipo-backtest-charts)
- [Complete Command Reference](#complete-command-reference)
- [Quick Start (Any Windows PC)](#quick-start-any-windows-pc)
- [Telegram Bot Setup (`@BotFather`)](#telegram-bot-setup-botfather)
- [Local Web Dashboard & HTML Report](#local-web-dashboard--html-report)
- [Sample Outputs](#sample-outputs)
- [Project Layout](#project-layout)
- [Security & Privacy Model](#security--privacy-model)
- [Running Tests & CI](#running-tests--ci)
- [Data Attribution & Disclaimer](#data-attribution--disclaimer)

---

## Why IPOQuant?

| Capability | Standard `kiteconnect` Alone | **IPOQuant v2.0** |
| --- | --- | --- |
| Account dashboard, holdings, funds, positions, orders, trades, P&L | Yes (paid/personal app) | Yes + daily token reuse & responsive cards |
| Live quotes, WebSocket ticks & 5-level depth | Paid API add-on | **Free** via official `kite` CLI fallback |
| Historical candles, terminal price charts & option chains | Paid API add-on | **Free** via official `kite` CLI |
| Technical indicators (SMA/EMA, RSI, MACD, Bollinger, ATR, VWAP) | Manual | Built in (`ta <SYM>`) |
| Mutual funds, GTTs, server-side alerts, auctions | Partial | Built in (`mf`, `gtt`, `alerts`, `auctions`) |
| Indian IPO GMP, scoring, backtesting, allotment odds & journal | Not available | Built in (`gmptoday.in` CC BY 4.0 + local cache) |
| Delivery charges & STCG/LTCG tax math + Console tradebook FIFO | Manual | Built in (`netpnl`, `tradebook`) |
| Order/GTT/alert execution | Un-guarded API call | **DRY-RUN default** + holdings/cash pre-flight + `CONFIRM` |
| Remote mobile check-ins | None | **READ-ONLY Telegram bot** locked to your `chat_id` |
| Browser snapshot | None | Built-in local dashboard (`web --open`) & HTML export |

---

## Version History / Changelog

```mermaid
flowchart LR
    V1["v1.0 — Core CLI<br/>Single-file connect.py<br/>OAuth + read-only REPL"] --> V2["v2.0 — Modular + IPO & Bot<br/>13-module ipoquant/ package<br/>Free Kite CLI, WebSocket, TA,<br/>IPO GMP backtest, Web UI,<br/>Telegram bot, guarded orders"]
    V2 --> V3["v3.0 — Intraday Edition<br/>intraday.py module<br/>Pivots/ORB, risk sizer,<br/>MIS charges, mover scanner,<br/>pre-trade plan & R-journal"]
```

| Version | Release Highlights |
| --- | --- |
| **v1.0** *(Foundation)* | Single-script interactive CLI (`connect.py`) with Zerodha Kite Connect OAuth (`127.0.0.1:8000`), daily `access_token.txt` reuse, responsive `rich` tables/cards, and core read-only commands: `dashboard`, `holdings`, `funds`, `positions`, `orders`, `trades`, `pnl`, `login`, `logout`, `help`, `exit`. |
| **v2.0** *(Modular + IPO + Bot)* | Refactored into `ipoquant/` package with `prompt_toolkit` Tab autocomplete & history, 10-min TTL JSON caching (`gmptoday.in` CC BY 4.0), IPO research (`ipos`, `ipo-score`, `ipo-perf`, `ipo-accuracy`, `ipo-backtest`, `ipo-cal` `.ics`, `portfolio-ipo`, `calc`, `allot`, `registrar`, `journal`), free official `kite` CLI integration (`indices`, `quote` fallback, `live` WebSocket with `▲`/`▼` arrows & 5-level depth + toast/webhook alerts, `search`, `candles`, `chart`, `ta`, `options`, `mf`, `gtt`, `alerts`, `auctions`, `preview-margin`), `netpnl` & `tradebook` FIFO tax analyzer, HTML `report` & live `web` dashboard, guarded dry-run writes (`buy`, `sell`, `modify`, `cancel`, `gtt-add`, `gtt-rm`, `alert-add`, `alert-rm`) with pre-flight checks & `CONFIRM`, `doctor`, PowerShell `ipoquant` shortcut, and locked READ-ONLY Telegram bot (`bot`, `bot-chatid`). |
| **v3.0** *(Intraday Edition)* | Added `ipoquant/intraday.py` for non-IPO daily stock trading: `levels` (PDH/PDL/PDC, Classic & Camarilla Pivots, ORB 15m/30m), `risk` (position sizer & R:R with MIS net target), `mis-pnl` (Zerodha intraday charges, ₹0 DP), `scan` (one-shot multi-stock mover/gap/day-position scanner), `plan` (unified `levels` + `risk` + `preview-margin MIS` checklist), `ijournal` (separate setup journal tracking R-multiples & win rate by setup), plus Telegram `/scan` & `/risk`. |

---

## Architecture

```mermaid
flowchart LR
    U["User<br/>PowerShell / Tab Complete"] --> CLI["IPOQuant REPL<br/>ipoquant/cli.py"]
    TG["Owner Telegram<br/>chat_id allowlist"] --> BOT["telegram_bot.py<br/>(READ-ONLY)"]
    BR["Browser<br/>127.0.0.1:8080"] --> WEB["web.py<br/>(Auto-refresh 60s)"]

    CLI --> KC["KiteSession<br/>kiteconnect API"]
    CLI --> KF["Official kite CLI<br/>clean_kite_env()"]
    CLI --> IPO["IPO Engine<br/>cache.py (10m TTL)"]
    CLI --> ANA["Analytics<br/>pandas / numpy"]
    CLI --> INT["intraday.py (v3.0)<br/>Pivots / Risk / Scan / MIS"]
    CLI --> TRD["trade.py<br/>Pre-flight + CONFIRM"]

    BOT --> KC
    BOT --> KF
    BOT --> IPO
    BOT --> INT
    WEB --> KC
    WEB --> IPO

    KC --> Z1["Zerodha Kite Connect"]
    KF --> Z2["api-mobile.kite.trade<br/>& wss://ws.kite.trade"]
    INT --> KF
    TRD --> KF
    IPO --> G["gmptoday.in<br/>CC BY 4.0 JSON Feeds"]
```

> **Note:** When invoking the official `kite.exe` CLI, IPOQuant strips `KITE_API_KEY`, `KITE_API_SECRET`, and `KITE_ACCESS_TOKEN` from the subprocess environment (`clean_kite_env()`) so `kite.exe` always uses its own built-in mobile API key cleanly without `` `api_key` is not trusted `` conflicts.

---

## Guarded Order Safety Flow

Every write command (`buy`, `sell`, `modify`, `cancel`, `gtt-add`, `gtt-rm`, `alert-add`, `alert-rm`) is **dry-run by default** and never hits Zerodha live without passing every gate below:

```mermaid
flowchart TD
    A["User runs buy / sell ..."] --> B{"Pre-flight Check<br/>(holdings & cash)"}
    B -- "Unowned CNC sell /<br/>open sell dup / low cash" --> X["BLOCKED<br/>Live execution prevented"]
    B -- "OK" --> C["Margin & Charge Preview<br/>(kite margins orders)"]
    C --> D["Dry-run Request Preview<br/>(--dry-run)"]
    D --> E{"--live flag<br/>provided?"}
    E -- "No" --> F["Stop safely<br/>(nothing sent)"]
    E -- "Yes" --> G{"User types exact<br/>CONFIRM?"}
    G -- "No / Ctrl+C" --> F
    G -- "Yes" --> H["Execute via kite CLI<br/>(--confirm)"]
```

---

## Intraday Toolkit (v3.0 Preview)

<p align="center">
  <img src="docs/intraday-overview.svg" alt="IPOQuant v3.0 — Intraday Pivot Ladder and Position Sizing R:R Preview" width="100%" />
</p>

> Extends IPOQuant beyond IPOs with **Classic & Camarilla Pivots**, **ORB 15m/30m**, **1%-rule position sizing**, **exact MIS charges (₹0 DP)**, **one-shot liquid scanner**, **unified pre-trade checklist**, and an **R-multiple setup journal**.

---

## Live IPO Backtest Charts

Generated directly from the cached `gmptoday.in` datasets (`performance.json` & `accuracy.json`, CC BY 4.0):

### Mainboard vs SME Performance (156 NSE-listed IPOs)

<p align="center">
  <img src="docs/ipo-backtest-segments.svg" alt="NSE IPO Backtest — Mainboard vs SME" width="100%" />
</p>

| Segment | Listed (`N`) | Green Listing | Median List | Median Now vs Issue |
| --- | ---: | ---: | ---: | ---: |
| **Mainboard** | 118 | 71% | +7.42% | **+14.00%** |
| **SME** | 38 | 47% | 0.00% | **-4.30%** |
| **All** | 156 | 65% | +4.32% | **+13.18%** |

### GMP Accuracy by Pre-Listing Bucket (121 scored IPOs)

<p align="center">
  <img src="docs/ipo-gmp-buckets.svg" alt="GMP Prediction Accuracy by Pre-Listing Bucket" width="100%" />
</p>

| GMP Bucket | Scored (`N`) | Green Open | Median GMP | Median Actual Open |
| --- | ---: | ---: | ---: | ---: |
| `<= 0%` | 21 | 38% | 0.0% | 0.0% |
| `0–10%` | 52 | 48% | +2.2% | 0.0% |
| `10–25%` | 19 | 79% | +19.1% | +16.7% |
| `> 25%` | 29 | **100%** | +40.8% | **+41.5%** |

---

## Complete Command Reference

### Portfolio (Zerodha)
| Command | Description |
| --- | --- |
| `dashboard` | Account summary, holdings value & P&L, positions, orders & available cash |
| `holdings` | Equity holdings (incl. T1 qty), avg price, LTP, value, P&L %, day % |
| `funds` *(alias: `balance`, `cash`)* | Margin breakdown: cash, opening balance, collateral, utilised, net |
| `positions` | Net and intraday positions with realised, unrealised & total P&L |
| `orders` | Today's order book (newest first, color-coded status) |
| `order-history <ID>` | Lifecycle events, partial fills & rejection reason for one order |
| `trades` | Executed trades with buy, sell & total turnover |
| `pnl` | Gross P&L breakdown across holdings and net/day positions |
| `netpnl <buy> <sell> <qty> [stcg\|ltcg\|none]` | Zerodha delivery charges + STT + DP + STCG (20%) / LTCG (12.5%) |
| `netpnl <SYM> [target] [stcg\|ltcg\|none]` | Same calculator directly against one of your holdings |
| `tradebook <csv_path>` | FIFO analysis of Zerodha Console CSV tradebook (STCG/LTCG, win rate) |
| `export <holdings\|positions\|orders\|trades>` | Export snapshot to timestamped CSV under `exports/` |
| `report [--open]` | Generate self-contained dark-mode HTML report with inline SVG charts |
| `web [port] [--open]` | Start live auto-refreshing local dashboard on `127.0.0.1:8080` |

### Market, Charts & Live WebSocket (Free Official Kite CLI)
| Command | Description |
| --- | --- |
| `indices` | NIFTY 50, NIFTY BANK, SENSEX & INDIA VIX live snapshot |
| `quote <SYM> [...]` | Quote snapshot (auto-falls back to free `kite market quote --json`) |
| `live <SYM \| holdings \| watch>` | Free WebSocket ticker with `▲`/`▼` arrows & `NEW HIGH`/`NEW LOW` flags |
| `live <SYM> --mode full --above P --below P --toast --notify` | Adds 5-level bid/ask depth, terminal bell, Windows toast & webhook alert |
| `search <q> [--exchange EX] [--limit N]` | Search NSE/BSE/NFO/MCX instrument master |
| `candles <SYM> [interval] [days]` | Historical OHLCV (`minute`…`day`) with trend sparkline |
| `chart <SYM> [interval] [days]` *(alias: `graph`)* | Multi-row terminal price graph with Y-axis ₹ labels |
| `ta <SYM> [interval] [days]` | SMA(20/50/200), EMA(12/26), RSI(14), MACD, Bollinger, ATR & VWAP |
| `options <UNDERLYING> [strikes] [--expiry YYYY-MM-DD]` | Option chain around ATM with spot, expiry, window PCR, CE/PE OI |
| `preview-margin <BUY\|SELL> <SYM> <QTY> [PRICE] [PRODUCT]` | Dry-run margin & exact charge preview |
| `watch [list\|add\|rm\|clear] [SYM]` | Local persistent watchlist (`watchlist.json`) |

### More Free Kite Account Data (Read-Only)
| Command | Description |
| --- | --- |
| `mf [holdings\|sips\|orders\|search <q>]` | Mutual fund DEMAT holdings, SIPs, 7d orders & ISIN/name search |
| `gtt` | List server-side GTT triggers |
| `alerts` | List server-side price alerts |
| `auctions` | Holdings available in current auctions |

### Intraday Trading (v3.0 — Free Official Kite CLI)
| Command | Description |
| --- | --- |
| `levels <SYM>` | PDH/PDL/PDC, Classic & Camarilla Pivot Points, ORB 15m/30m |
| `risk <cap> <risk%> <entry> <sl> [target]` | Position sizer, max risk ₹, R:R ratio & MIS net profit |
| `mis-pnl <buy> <sell> <qty>` | Zerodha intraday MIS charges (STT 0.025% sell, no DP charge) & breakeven |
| `scan [nifty\|watch]` | Multi-stock intraday scanner (Chg %, Gap %, Day Range Pos %, Volume) |
| `plan <SYM> <cap> <risk%> <entry> <sl> [tgt]` | Unified pre-trade checklist: `levels` + `risk` + `preview-margin MIS` |
| `ijournal [list\|add\|close\|summary\|rm]` | Local intraday setup journal with R-multiple & win rate by setup |

### IPO Research & Personal Tracker (No Login Required)
| Command | Description |
| --- | --- |
| `ipos [-r]` | Upcoming & open IPOs with price band, lot, min inv., GMP & est. gain |
| `ipo-score [-r]` | Heuristic `0–100` conviction/risk score using GMP spread & type |
| `ipo-perf [n\|query]` | Listed IPO performance vs issue & listing price across NSE issues |
| `ipo-accuracy [n\|query]` | Pre-list GMP vs actual NSE open accuracy audit |
| `ipo-backtest [-r]` | Mainboard vs SME & GMP bucket historical backtest |
| `ipo-cal [ics]` | Open/close countdowns; add `ics` to export `.ics` calendar file |
| `portfolio-ipo` *(alias: `pipo`)* | Cross-reference your Zerodha holdings to IPO listing & GMP data |
| `calc <price> <lot> [lots] [gmp]` | Cost, category (`Retail`/`sNII`/`bNII`) & est. listing profit |
| `allot <sub_x> [apps] [amt_each]` | Lottery allotment odds per PAN & across family PANs |
| `registrar [query]` | Official allotment check portals (MUFG Intime, KFinTech, Bigshare, BSE, NSE…) |
| `journal [list\|add\|status\|summary\|rm]` | Local IPO application log (`journal.json`) |

### Guarded Writes (DRY-RUN by default — add `--live` & type `CONFIRM`)
| Command | Description |
| --- | --- |
| `buy <SYM> <QTY> [PRICE\|MARKET] [CNC\|MIS\|NRML] [--variety V] [--live]` | Guarded buy order with pre-flight cash check |
| `sell <SYM> <QTY> [PRICE\|MARKET] [CNC\|MIS\|NRML] [--variety V] [--live]` | Guarded sell order with holdings & open-sell-duplicate check |
| `modify <ORDER_ID> [--price P] [--qty Q] [--variety V] [--live]` | Modify an open/pending order |
| `cancel <ORDER_ID> [--variety V] [--live]` | Cancel an open/pending order |
| `gtt-add <BUY\|SELL> <SYM> <QTY> <TRIGGER> <PRICE> [PRODUCT] [--live]` | Create single-leg GTT trigger |
| `gtt-rm <TRIGGER_ID> [--live]` | Delete a GTT trigger |
| `alert-add <SYM> <OP> <VALUE> [NAME] [--live]` | Create server-side price alert |
| `alert-rm <UUID> [--live]` | Delete a server-side price alert |

### Telegram, Utilities & Session
| Command | Description |
| --- | --- |
| `notify <message>` | Send Telegram/Discord webhook alert using `.env` |
| `bot` | Start interactive **READ-ONLY** Telegram bot (locked to `TELEGRAM_CHAT_ID`) |
| `bot-chatid` | Print your Telegram `chat_id` from recent bot messages |
| `kite-tui` | Launch official Zerodha Kite CLI TUI (press `6` for IPO & Bids; `q` to return) |
| `doctor` | Verify `.env`, saved token, Kite Connect session, `kite.exe` & cache |
| `cache-clear` | Clear cached `gmptoday.in` JSON responses |
| `login` / `logout` / `clear` / `help` / `exit` | Session & terminal utilities |

---

## Quick Start (Any Windows PC)

### 1. Prerequisites
- **Python 3.12+** (with *"Add python.exe to PATH"* checked)
- **Official Zerodha Kite CLI** *(free — powers `live`, `chart`, `ta`, `options`, `mf`, `indices`, `quote` fallback, and guarded orders)*:
  ```powershell
  irm https://raw.githubusercontent.com/zerodha/kite-cli/main/scripts/install.ps1 | iex
  # Open a new PowerShell window and sign in:
  kite auth login
  ```

### 2. Install & Configure
```powershell
git clone https://github.com/<your-username>/IPOQuant.git
cd IPOQuant
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env
```

Edit `.env` with your own Kite Connect app credentials (set the app's **Redirect URL** to **`http://127.0.0.1:8000/`**):
```env
KITE_API_KEY=your_kite_api_key
KITE_API_SECRET=your_kite_api_secret

# Optional: Telegram bot & notifications
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=

# Optional: Discord webhook notifications
DISCORD_WEBHOOK_URL=
```

### 3. Run
```powershell
.\venv\Scripts\python.exe .\connect.py
```

### Optional: Launch from Anywhere (`ipoquant` shortcut)
Add to your PowerShell `$PROFILE` (`notepad $PROFILE`), adjusting the path if needed:
```powershell
function ipoquant {
    Push-Location "C:\Users\<You>\IPOQuant"
    try { .\venv\Scripts\python.exe .\connect.py } finally { Pop-Location }
}
```

---

## Telegram Bot Setup (`@BotFather`)

1. Open Telegram → message **`@BotFather`** → send **`/newbot`** → copy the bot token.
2. Add `TELEGRAM_BOT_TOKEN=<token>` to `.env`.
3. Start `ipoquant`, send `hi` to your new bot in Telegram, then run **`bot-chatid`** inside `IPOQuant >`.
4. Add `TELEGRAM_CHAT_ID=<your_id>` to `.env`.
5. Restart `ipoquant` and run **`bot`** (`Ctrl + C` in PowerShell to stop).

**Available Telegram commands (strictly read-only, locked to `TELEGRAM_CHAT_ID`):**
`/dashboard`, `/holdings`, `/funds`, `/positions`, `/orders`, `/pnl`, `/indices`, `/quote <SYM>`, `/scan`, `/risk <cap> <%> <entry> <sl> [tgt]`, `/ipos`, `/score`, `/perf [query]`, `/calc <p> <lot> [lots] [gmp]`, `/allot <x> [apps] [amt]`, `/journal`, `/help`

---

## Local Web Dashboard & HTML Report

- **Live local browser view:** run `web --open` inside `IPOQuant >` → opens `http://127.0.0.1:8080/` (60s auto-refresh, SVG backtest charts, holdings, upcoming & recent IPOs) and JSON status at `/api/status`. Press `Ctrl + C` to stop.
- **Static shareable snapshot:** run `report --open` → saves a self-contained dark-mode HTML file under `exports/` (zero external CDN dependencies).

---

## Sample Outputs

```text
IPOQuant > allot 12.5 3 14840
┌─ IPO Allotment Odds (Lottery Model) ───┐
│ Category Sub.                   12.50x │
│ Unique PAN Apps                      3 │
│ Odds per PAN         8.00% (1 in 12.5) │
│ Odds >= 1 Allotment             22.13% │
│ Expected Allotments        0.24 lot(s) │
│ Capital Blocked             ₹44,520.00 │
└────────────────────────────────────────┘

IPOQuant > netpnl 425 503.8 35 stcg
┌─ Net P&L & Tax Estimator ────────────────────────┐
│ Buy Value              ₹14,875.00 (35 @ ₹425.00) │
│ Sell Value             ₹17,633.00 (35 @ ₹503.80) │
│ Gross P&L                             +₹2,758.00 │
│ Total Charges                             ₹51.52 │
│ Net Before Tax                        +₹2,706.48 │
│ STCG (20%)                               ₹541.30 │
│ Est. Take-Home P&L          +₹2,165.19 (+14.56%) │
│ Breakeven Price                          ₹426.47 │
└──────────────────────────────────────────────────┘
```

---

## Project Layout

```text
IPOQuant/
├── connect.py                  # Entrypoint calling ipoquant.cli.run_repl()
├── requirements.txt            # Python dependencies
├── .env.example                # Safe credentials template (no secrets)
├── docs/
│   ├── terminal-preview.svg    # Demo terminal preview graphic
│   ├── intraday-overview.svg   # v3.0 intraday pivot ladder & R:R preview
│   ├── ipo-backtest-segments.svg
│   └── ipo-gmp-buckets.svg
├── ipoquant/
│   ├── __init__.py             # Package version (3.0.0)
│   ├── config.py               # Paths, URLs, cache TTL, clean_kite_env()
│   ├── formatting.py           # Rich console, INR/P&L helpers, compact cards
│   ├── auth.py                 # Kite Connect OAuth login & daily token reuse
│   ├── cache.py                # 10-min TTL JSON cache + offline fallback
│   ├── portfolio.py            # Account views, order-history, netpnl, export, quote/watch
│   ├── kite_free.py            # Free Kite CLI wrappers, ASCII chart, preview-margin
│   ├── stream.py               # Free WebSocket ticker, ▲/▼ arrows, 5-level depth, alerts
│   ├── analytics.py            # Technical indicators (`ta`) & FIFO tradebook analyzer
│   ├── intraday.py             # v3.0: pivots/ORB, risk sizer, MIS charges, scanner, plan, ijournal
│   ├── ipo.py                  # IPO feeds, scoring, backtest, allotment odds, calendar
│   ├── journal.py              # Local IPO application tracker (`journal.json`)
│   ├── extras.py               # HTML report, registrar directory, toast & webhook alerts
│   ├── trade.py                # Guarded buy/sell/modify/cancel, GTT & alert writes
│   ├── telegram_bot.py         # Interactive READ-ONLY Telegram bot + chat_id helper
│   ├── web.py                  # Local read-only web dashboard (127.0.0.1:8080)
│   └── cli.py                  # Interactive REPL (Tab autocomplete + arrow history)
├── tests/
│   └── test_ipoquant.py        # 14 unit tests
└── .github/workflows/
    └── tests.yml               # CI byte-compile + unittest workflow
```

---

## Security & Privacy Model

- **Git-ignored local state:** `.env`, `access_token.txt`, `venv/`, `exports/`, `watchlist.json`, `journal.json`, `intraday_journal.json`, `cache/`, `.ipoquant_history`, `secrets/`.
- **Local-only servers:** OAuth callback (`127.0.0.1:8000`) and web dashboard (`127.0.0.1:8080`) bind strictly to localhost.
- **Telegram lockdown:** only `TELEGRAM_CHAT_ID` can query the bot; write/order commands do not exist on Telegram.
- **Order safety:** all write commands default to `--dry-run`; live orders additionally require passing holdings/cash/open-sell pre-flight checks **and** typing exact `CONFIRM`.
- **Credential isolation:** `KITE_API_KEY`, `KITE_API_SECRET`, and `KITE_ACCESS_TOKEN` are stripped from `kite.exe` subprocesses.

---

## Running Tests & CI

```powershell
.\venv\Scripts\python.exe -m compileall -q connect.py ipoquant tests
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

The GitHub Actions workflow in [.github/workflows/tests.yml](.github/workflows/tests.yml) automatically runs both checks on pushes and pull requests to `main`.

---

## Data Attribution & Disclaimer

- **Public IPO datasets** (`gmp.json`, `performance.json`, `accuracy.json`) are sourced from **[gmptoday.in](https://gmptoday.in)** under **[CC BY 4.0](https://creativecommons.org/licenses/by/4.0/)**.
- **Disclaimer:** IPOQuant is for personal research, portfolio monitoring, and educational purposes only. GMP figures, heuristic scores, technical indicators, and tax estimates are **not financial or tax advice**.
