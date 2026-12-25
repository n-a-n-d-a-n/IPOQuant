# IPOQuant v2.0

A modular terminal workspace combining **Zerodha Kite Connect**, the **official free Zerodha Kite CLI** (`kite 0.2.11`), and **Indian IPO research & analytics** — **read-only by default** with strictly guarded dry-run order commands.

## Quick Start

```powershell
cd C:\Users\kabra\IPOQuant
.\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # then fill in your own KITE_API_KEY / KITE_API_SECRET
.\venv\Scripts\python.exe .\connect.py
```

Optional PowerShell shortcut (add to `$PROFILE`):
```powershell
function ipoquant { Push-Location C:\Users\kabra\IPOQuant; try { .\venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # then fill in your own KITE_API_KEY / KITE_API_SECRET
.\venv\Scripts\python.exe .\connect.py } finally { Pop-Location } }
```

## Command Overview

- **Portfolio (Zerodha):** `dashboard`, `holdings`, `funds` (`balance` / `cash`), `positions`, `orders`, `order-history <ID>`, `trades`, `pnl`, `netpnl <arg>`, `tradebook <csv>`, `export <tbl>`, `report [--open]`, `web [port] [--open]`
- **Market & Charts (Free Kite CLI):** `indices`, `quote <SYM>`, `live <SYM> [--mode full] [--above P] [--below P] [--toast] [--notify]`, `search <q>`, `candles <SYM> [interval] [days]`, `chart <SYM>` (`graph`), `ta <SYM>`, `options <SYM>`, `preview-margin`, `watch [list|add|rm|clear]`
- **More Free Kite Account Data:** `mf [holdings|sips|orders|search <q>]`, `gtt`, `alerts`, `auctions`
- **IPO Research & Tools:** `ipos [-r]`, `ipo-score [-r]`, `ipo-perf [q]`, `ipo-accuracy [q]`, `ipo-backtest`, `ipo-cal [ics]`, `portfolio-ipo`, `calc <p> <lot> [lots] [gmp]`, `allot <x> [n] [amt]`, `registrar [q]`, `journal [list|add|status|summary|rm]`
- **Guarded Writes (DRY-RUN by default):** `buy`, `sell`, `modify`, `cancel`, `gtt-add`, `gtt-rm`, `alert-add`, `alert-rm` — live execution requires both `--live`, passing holdings/cash pre-flight checks (for orders), **and** typing exact `CONFIRM`
- **Notifications & Bot:** `notify <msg>`, `bot` (interactive read-only Telegram bot locked to `TELEGRAM_CHAT_ID`), `bot-chatid` (helper to grab your chat ID)
- **Utilities:** `kite-tui`, `doctor`, `cache-clear`, `login`, `logout`, `clear`, `help`, `exit`

## Project Layout

```text
IPOQuant/
├── connect.py              # Entrypoint calling ipoquant.cli.run_repl()
├── ipoquant/
│   ├── config.py           # Paths, URLs, cache TTL, clean kite.exe env helper
│   ├── formatting.py       # Rich console, INR/P&L helpers, compact card renderer
│   ├── auth.py             # Kite Connect OAuth login & daily token reuse
│   ├── cache.py            # Local 10-min TTL JSON cache with offline fallback
│   ├── portfolio.py        # Account views, order-history, netpnl, CSV export, quote/watch
│   ├── kite_free.py        # Free Kite CLI wrappers, ASCII chart, preview-margin
│   ├── stream.py           # Free WebSocket ticker, ▲/▼ arrows, 5-level depth, toast alerts
│   ├── analytics.py        # Technical indicators (`ta`) & FIFO tradebook analyzer
│   ├── ipo.py              # IPO feeds, scoring, backtest, allotment odds, calendar
│   ├── journal.py          # Local IPO application tracker (`journal.json`)
│   ├── extras.py           # HTML dashboard report, registrar directory, Windows toast
│   ├── trade.py            # Guarded buy/sell/modify/cancel, GTT & alert writes + pre-flight checks
│   ├── telegram_bot.py     # Interactive READ-ONLY Telegram bot + chat_id helper
│   ├── web.py              # Lightweight local read-only web dashboard (`127.0.0.1:8080`)
│   └── cli.py              # Interactive REPL (Tab autocomplete + arrow history)
├── tests/
│   └── test_ipoquant.py    # Unit tests
└── .github/workflows/
    └── tests.yml           # CI compile + unittest workflow
```

## Running Tests

```powershell
.\venv\Scripts\python.exe -m unittest discover -s tests -v
```

## Data Attribution & Privacy

- Public IPO datasets (`gmp.json`, `performance.json`, `accuracy.json`) come from [gmptoday.in](https://gmptoday.in) under **CC BY 4.0**.
- `.env`, `access_token.txt`, `exports/`, `watchlist.json`, `journal.json`, `cache/`, and `.ipoquant_history` are all listed in `.gitignore`.
- When invoking the official `kite` CLI, `KITE_API_KEY`, `KITE_API_SECRET`, and `KITE_ACCESS_TOKEN` are stripped from the subprocess environment so `kite.exe` uses its own built-in key.
