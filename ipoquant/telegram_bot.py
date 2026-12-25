import os
import time

import requests

from .cache import fetch_json_cached
from .config import (
    GMPTODAY_ACCURACY_URL,
    GMPTODAY_GMP_URL,
    GMPTODAY_PERF_URL,
)
from .formatting import console, normalize_symbol, to_float, to_int
from .intraday import DEFAULT_SCAN_BASKET, calculate_position_size
from .ipo import _score_ipo
from .journal import _entry_pnl, _load_journal
from .kite_free import DEFAULT_INDICES, _run_kite_json
from .portfolio import fetch_quotes_with_fallback


def _plain_inr(value: float, signed: bool = False) -> str:
    amount = to_float(value)
    if signed:
        prefix = "+" if amount > 0 else ("-" if amount < 0 else "")
        return f"{prefix}\u20b9{abs(amount):,.2f}"
    prefix = "-" if amount < 0 else ""
    return f"{prefix}\u20b9{abs(amount):,.2f}"


def _tg_call(token: str, method: str, payload: dict | None = None, timeout: int = 35) -> dict | None:
    try:
        r = requests.post(
            f"https://api.telegram.org/bot{token}/{method}",
            json=payload or {},
            timeout=timeout,
        )
        if not r.ok:
            return None
        data = r.json()
        return data if data.get("ok") else None
    except requests.RequestException:
        return None


def _send_reply(token: str, chat_id: str, text: str) -> None:
    # Telegram message limit is 4096 chars
    msg = text[:4000]
    _tg_call(token, "sendMessage", {"chat_id": chat_id, "text": msg}, timeout=10)


def handle_bot_command(session, text: str) -> str | None:
    """Process one read-only Telegram command and return plain-text reply (or None to ignore)."""
    raw = (text or "").strip()
    if not raw.startswith("/"):
        return None

    parts = raw.split()
    cmd = parts[0].split("@", 1)[0].lower()
    args = parts[1:]

    if cmd in {"/start", "/help"}:
        return (
            "IPOQuant Bot (READ-ONLY)\n\n"
            "Portfolio:\n"
            "/dashboard - Account summary\n"
            "/holdings - Equity holdings\n"
            "/funds - Available cash & margin\n"
            "/positions - Net positions\n"
            "/orders - Today's orders\n"
            "/pnl - Gross P&L summary\n\n"
            "Market:\n"
            "/indices - NIFTY, BANKNIFTY, SENSEX, VIX\n"
            "/quote <SYM> - Quote snapshot\n"
            "/scan - Liquid stocks mover & gap scanner\n"
            "/risk <cap> <%> <entry> <sl> [tgt]\n\n"
            "IPO Research:\n"
            "/ipos - Upcoming/open IPOs with GMP\n"
            "/score - Conviction scores\n"
            "/perf [query] - Listed IPO performance\n"
            "/calc <price> <lot> [lots] [gmp]\n"
            "/allot <sub_x> [apps] [amt]\n"
            "/journal - Application journal summary\n\n"
            "Note: live order placement is disabled on Telegram for safety."
        )

    if cmd == "/dashboard":
        if not session.is_authenticated:
            return "Not logged in to Zerodha on IPOQuant desktop."
        profile = session.kite.profile()
        holdings = session.kite.holdings()
        positions = session.kite.positions().get("net", [])
        orders = session.kite.orders()
        cash = to_float((session.kite.margins("equity").get("available") or {}).get("cash"))
        h_val = sum(to_float(h.get("last_price")) * (to_int(h.get("quantity")) + to_int(h.get("t1_quantity"))) for h in holdings)
        h_pnl = sum(to_float(h.get("pnl")) for h in holdings)
        return (
            f"IPOQuant Dashboard\n"
            f"Account: {profile.get('user_name', '-')}\n"
            f"Holdings: {len(holdings)} | Value: {_plain_inr(h_val)}\n"
            f"Holdings P&L: {_plain_inr(h_pnl, signed=True)}\n"
            f"Net Positions: {len(positions)}\n"
            f"Today's Orders: {len(orders)}\n"
            f"Available Cash: {_plain_inr(cash)}"
        )

    if cmd == "/holdings":
        if not session.is_authenticated:
            return "Not logged in to Zerodha on IPOQuant desktop."
        holdings = session.kite.holdings()
        if not holdings:
            return "No holdings found."
        lines = ["Holdings:"]
        total_pnl = 0.0
        for h in sorted(holdings, key=lambda x: str(x.get("tradingsymbol", ""))):
            qty = to_int(h.get("quantity")) + to_int(h.get("t1_quantity"))
            avg = to_float(h.get("average_price"))
            ltp = to_float(h.get("last_price"))
            pnl = to_float(h.get("pnl")) if h.get("pnl") is not None else (ltp - avg) * qty
            pct = (pnl / (avg * qty) * 100) if (avg * qty) > 0 else 0.0
            total_pnl += pnl
            lines.append(f"- {h.get('tradingsymbol')}: {qty} @ {_plain_inr(avg)} | LTP {_plain_inr(ltp)} | {_plain_inr(pnl, True)} ({pct:+.2f}%)")
        lines.append(f"Total P&L: {_plain_inr(total_pnl, True)}")
        return "\n".join(lines)

    if cmd in {"/funds", "/balance", "/cash"}:
        if not session.is_authenticated:
            return "Not logged in to Zerodha on IPOQuant desktop."
        eq = session.kite.margins("equity") or {}
        avail = eq.get("available") or {}
        return (
            "Equity Funds:\n"
            f"Available Cash: {_plain_inr(avail.get('cash'))}\n"
            f"Collateral: {_plain_inr(avail.get('collateral'))}\n"
            f"Live Balance: {_plain_inr(avail.get('live_balance'))}\n"
            f"Net Available: {_plain_inr(eq.get('net'))}"
        )

    if cmd == "/positions":
        if not session.is_authenticated:
            return "Not logged in to Zerodha on IPOQuant desktop."
        net = session.kite.positions().get("net", [])
        if not net:
            return "No open positions."
        lines = ["Net Positions:"]
        for p in net:
            lines.append(f"- {p.get('tradingsymbol')} ({p.get('product')}): qty {to_int(p.get('quantity'))} | P&L {_plain_inr(p.get('pnl'), True)}")
        return "\n".join(lines)

    if cmd == "/orders":
        if not session.is_authenticated:
            return "Not logged in to Zerodha on IPOQuant desktop."
        orders = session.kite.orders()
        if not orders:
            return "No orders placed today."
        lines = [f"Today's Orders ({len(orders)}):"]
        for o in orders[-15:]:
            lines.append(f"- {o.get('transaction_type')} {o.get('quantity')} {o.get('tradingsymbol')} | {o.get('status')}")
        return "\n".join(lines)

    if cmd == "/pnl":
        if not session.is_authenticated:
            return "Not logged in to Zerodha on IPOQuant desktop."
        h_pnl = sum(to_float(h.get("pnl")) for h in session.kite.holdings())
        p_pnl = sum(to_float(p.get("pnl")) for p in session.kite.positions().get("net", []))
        return (
            "Gross P&L Summary:\n"
            f"Holdings P&L: {_plain_inr(h_pnl, True)}\n"
            f"Net Positions P&L: {_plain_inr(p_pnl, True)}\n"
            f"Combined P&L: {_plain_inr(h_pnl + p_pnl, True)}"
        )

    if cmd == "/indices":
        data = _run_kite_json(["market", "quote", *DEFAULT_INDICES])
        if not isinstance(data, dict) or not data:
            return "Could not fetch indices (check kite-tui login)."
        lines = ["Market Indices:"]
        for sym in DEFAULT_INDICES:
            q = data.get(sym) or {}
            ohlc = q.get("ohlc") or {}
            ltp = to_float(q.get("last_price"))
            prev = to_float(ohlc.get("close"))
            chg = to_float(q.get("net_change")) if q.get("net_change") is not None else (ltp - prev)
            pct = (chg / prev * 100) if prev > 0 else 0.0
            lines.append(f"- {sym.split(':', 1)[-1]}: {ltp:,.2f} ({chg:+,.2f}, {pct:+.2f}%)")
        return "\n".join(lines)

    if cmd == "/quote":
        if not args:
            return "Usage: /quote <SYMBOL>"
        sym = normalize_symbol(args[0])
        quotes, src = fetch_quotes_with_fallback(session, [sym])
        if not quotes or sym not in quotes:
            return f"No quote data found for {sym}."
        q = quotes[sym]
        ohlc = q.get("ohlc") or {}
        ltp = to_float(q.get("last_price"))
        prev = to_float(ohlc.get("close"))
        chg = ltp - prev if prev > 0 else 0.0
        pct = (chg / prev * 100) if prev > 0 else 0.0
        return (
            f"{sym} ({src}):\n"
            f"LTP: {_plain_inr(ltp)} ({_plain_inr(chg, True)}, {pct:+.2f}%)\n"
            f"O: {_plain_inr(ohlc.get('open'))} | H: {_plain_inr(ohlc.get('high'))} | L: {_plain_inr(ohlc.get('low'))} | C: {_plain_inr(prev)}"
        )

    if cmd == "/ipos":
        data, src = fetch_json_cached(GMPTODAY_GMP_URL, "gmp")
        ipos = data.get("ipos") or []
        if not ipos:
            return "No upcoming/open IPOs right now."
        lines = [f"Upcoming & Open IPOs ({src}):"]
        for i in ipos:
            est = f"{to_float(i.get('est_listing_gain_pct')):+.1f}%" if i.get("est_listing_gain_pct") is not None else "-"
            lines.append(
                f"- {i.get('name')} ({i.get('type')}) | {i.get('bidding')}\n"
                f"  Price {_plain_inr(i.get('price_band'))} | Min {_plain_inr(i.get('min_investment'))} | GMP est {est}"
            )
        lines.append("Source: gmptoday.in (CC-BY-4.0)")
        return "\n".join(lines)

    if cmd == "/score":
        gmp_data, _ = fetch_json_cached(GMPTODAY_GMP_URL, "gmp")
        over_pct = 57.0
        try:
            acc_data, _ = fetch_json_cached(GMPTODAY_ACCURACY_URL, "accuracy")
            over_pct = to_float((acc_data.get("summary") or {}).get("over_pct") or 57.0)
        except Exception:
            pass
        ipos = gmp_data.get("ipos") or []
        if not ipos:
            return "No IPOs to score right now."
        lines = ["IPO Conviction Scores (heuristic):"]
        for ipo in ipos:
            sc, _, notes = _score_ipo(ipo, over_pred_pct=over_pct)
            lines.append(f"- {ipo.get('name')} ({ipo.get('type')}): {sc}/100\n  {'; '.join(notes)}")
        return "\n".join(lines)

    if cmd == "/perf":
        data, _ = fetch_json_cached(GMPTODAY_PERF_URL, "performance")
        ipos = data.get("ipos") or []
        q = " ".join(args).strip().lower()
        filtered = [x for x in ipos if q in str(x.get("symbol", "")).lower() or q in str(x.get("name", "")).lower()][:5] if q else ipos[:5]
        if not filtered:
            return f"No listed IPOs matched '{q}'."
        lines = ["Listed IPO Performance:"]
        for p in filtered:
            vs = "withheld" if p.get("returns_withheld") else f"{to_float(p.get('vs_issue_pct')):+.2f}%"
            lines.append(f"- {p.get('symbol')} ({p.get('listed_date')}): Issue {_plain_inr(p.get('issue_price'))} | Close {_plain_inr(p.get('last_close'))} ({vs})")
        lines.append("Source: gmptoday.in (CC-BY-4.0)")
        return "\n".join(lines)

    if cmd == "/calc":
        if len(args) < 2:
            return "Usage: /calc <price> <lot_size> [lots=1] [gmp=0]"
        try:
            price = float(args[0])
            lot = int(args[1])
            lots = int(args[2]) if len(args) >= 3 else 1
            gmp = float(args[3]) if len(args) >= 4 else 0.0
        except ValueError:
            return "Invalid numbers."
        shares = lot * lots
        inv = price * shares
        cat = "Retail" if inv <= 200_000 else ("sNII" if inv <= 1_000_000 else "bNII")
        msg = f"IPO Calc: {shares} sh @ {_plain_inr(price)} = {_plain_inr(inv)} ({cat})"
        if gmp != 0:
            msg += f"\nEst. Listing: {_plain_inr(price + gmp)} | Est. Profit: {_plain_inr(gmp * shares, True)} ({gmp / price * 100:+.2f}%)"
        return msg

    if cmd == "/allot":
        if not args:
            return "Usage: /allot <sub_x> [apps=1] [amt_each=0]"
        try:
            sub_x = float(args[0])
            apps = int(args[1]) if len(args) >= 2 else 1
            amt = float(args[2]) if len(args) >= 3 else 0.0
        except ValueError:
            return "Invalid numbers."
        if sub_x <= 0 or apps <= 0:
            return "Subscription and applications must be positive."
        p_one = 1.0 if sub_x <= 1 else 1.0 / sub_x
        p_any = 1.0 - ((1.0 - p_one) ** apps)
        msg = f"Allotment Odds ({sub_x:.2f}x, {apps} PAN):\nPer PAN: {p_one * 100:.2f}%\nAt least 1: {p_any * 100:.2f}%"
        if amt > 0:
            msg += f"\nCapital Blocked: {_plain_inr(amt * apps)}"
        return msg

    if cmd == "/scan":
        data = _run_kite_json(["market", "quote", *DEFAULT_SCAN_BASKET])
        if not isinstance(data, dict) or not data:
            return "Could not run scanner (check kite-tui login)."
        items = []
        for sym in DEFAULT_SCAN_BASKET:
            q = data.get(sym) or {}
            ohlc = q.get("ohlc") or {}
            ltp = to_float(q.get("last_price"))
            prev = to_float(ohlc.get("close"))
            if ltp > 0 and prev > 0:
                items.append((sym.split(":", 1)[-1], ltp, (ltp - prev) / prev * 100.0))
        items.sort(key=lambda x: abs(x[2]), reverse=True)
        lines = ["Intraday Movers:"]
        for s, ltp, pct in items[:8]:
            lines.append(f"- {s}: {_plain_inr(ltp)} ({pct:+.2f}%)")
        return "\n".join(lines)

    if cmd == "/risk":
        if len(args) < 4:
            return "Usage: /risk <capital> <risk_pct> <entry> <sl> [target]"
        try:
            cap, rpct, entry, sl = float(args[0]), float(args[1]), float(args[2]), float(args[3])
            tgt = float(args[4]) if len(args) >= 5 else None
            r = calculate_position_size(cap, rpct, entry, sl, tgt)
        except ValueError as err:
            return f"Invalid input: {err}"
        msg = f"{r['direction']} | Qty: {r['qty']} | Risk: {_plain_inr(r['actual_risk'])} | Cap: {_plain_inr(r['capital_used'])}"
        if r["rr_ratio"] is not None:
            msg += f"\nR:R 1:{r['rr_ratio']:.2f} | MIS Net @ Target: {_plain_inr(r['mis_net_target'], True)}"
        return msg

    if cmd == "/journal":
        entries = _load_journal()
        if not entries:
            return "Journal is empty."
        allotted = sum(1 for e in entries if str(e.get("status", "")).lower() in {"allotted", "listed", "sold"})
        refunded = sum(1 for e in entries if str(e.get("status", "")).lower() == "refunded")
        pending = sum(1 for e in entries if str(e.get("status", "")).lower() == "applied")
        pnls = [p for e in entries if (p := _entry_pnl(e)) is not None]
        return (
            f"Journal Summary:\nTotal: {len(entries)} | Pending: {pending} | Allotted: {allotted} | Refunded: {refunded}\n"
            f"Realised Gross P&L: {_plain_inr(sum(pnls), True) if pnls else '-'}"
        )

    return f"Unknown command: {cmd}. Send /help for available commands."


def cmd_bot_chatid() -> None:
    """Helper to fetch the sender's Telegram chat_id from recent bot updates."""
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    if not token:
        console.print(
            "[yellow]TELEGRAM_BOT_TOKEN not set in .env.[/yellow]\n"
            "[dim]1. Message @BotFather on Telegram -> /newbot\n"
            "2. Put TELEGRAM_BOT_TOKEN=<token> into C:\\Users\\kabra\\IPOQuant\\.env\n"
            "3. Send 'hi' to your new bot, then run 'bot-chatid' again.[/dim]"
        )
        return

    data = _tg_call(token, "getUpdates", {"limit": 10}, timeout=10)
    if not data:
        console.print("[red]Could not fetch updates. Check TELEGRAM_BOT_TOKEN and network.[/red]")
        return

    found = {}
    for u in data.get("result") or []:
        msg = u.get("message") or {}
        chat = msg.get("chat") or {}
        if chat.get("id") is not None:
            found[str(chat["id"])] = chat.get("first_name") or chat.get("username") or "chat"

    if not found:
        console.print("[dim]No messages yet. Open your bot in Telegram, send 'hi', then re-run 'bot-chatid'.[/dim]")
        return

    console.print("[bold cyan]Recent Telegram Chats:[/bold cyan]")
    for cid, label in found.items():
        console.print(f"  TELEGRAM_CHAT_ID=[green]{cid}[/green]  [dim]({label})[/dim]")
    console.print("[dim]Copy the ID above into your .env file, then run 'bot'.[/dim]")


def cmd_bot(session) -> None:
    token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    allowed_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()

    if not token or not allowed_chat:
        console.print(
            "[yellow]Telegram bot is not configured yet.[/yellow]\n"
            "[dim]Setup (takes ~1 minute):\n"
            "  1. Message @BotFather on Telegram -> /newbot -> copy the token\n"
            "  2. Add TELEGRAM_BOT_TOKEN=<token> to .env\n"
            "  3. Restart IPOQuant, send 'hi' to your bot, run 'bot-chatid'\n"
            "  4. Add TELEGRAM_CHAT_ID=<id> to .env\n"
            "  5. Restart IPOQuant and run 'bot'[/dim]"
        )
        return

    console.print("[bold cyan]IPOQuant Telegram Bot running (READ-ONLY)...[/bold cyan]")
    console.print(f"[dim]Restricted to chat_id {allowed_chat} | Send /help in Telegram | Press Ctrl+C to stop[/dim]")

    offset = 0
    try:
        while True:
            data = _tg_call(token, "getUpdates", {"offset": offset, "timeout": 20}, timeout=28)
            if not data:
                time.sleep(2)
                continue
            for upd in data.get("result") or []:
                offset = max(offset, to_int(upd.get("update_id")) + 1)
                msg = upd.get("message") or {}
                chat_id = str((msg.get("chat") or {}).get("id", ""))
                text = str(msg.get("text") or "")

                # Strict allowlist: silently ignore everyone except configured owner chat_id
                if chat_id != allowed_chat or not text.startswith("/"):
                    continue

                try:
                    reply = handle_bot_command(session, text)
                except Exception as err:
                    reply = f"Error running {text.split()[0]}: {type(err).__name__}"

                if reply:
                    _send_reply(token, chat_id, reply)
                    console.print(f"  [dim]Handled Telegram command:[/dim] {text.split()[0]}")
    except KeyboardInterrupt:
        console.print("\n[dim]Stopped Telegram bot.[/dim]")
