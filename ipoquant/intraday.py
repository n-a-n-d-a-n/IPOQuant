import json
from collections import defaultdict
from datetime import date, datetime, timedelta
from pathlib import Path

from rich import box
from rich.table import Table

from .config import BASE_DIR
from .formatting import (
    console,
    fmt_inr,
    fmt_pct,
    fmt_pnl,
    normalize_symbol,
    render_compact_card,
    to_float,
    to_int,
)
from .kite_free import _run_kite_json, cmd_preview_margin
from .portfolio import _load_watchlist

IJOURNAL_FILE = BASE_DIR / "intraday_journal.json"

DEFAULT_SCAN_BASKET = [
    "NSE:RELIANCE",
    "NSE:TCS",
    "NSE:HDFCBANK",
    "NSE:INFY",
    "NSE:ICICIBANK",
    "NSE:SBIN",
    "NSE:ITC",
    "NSE:LT",
    "NSE:BHARTIARTL",
    "NSE:AXISBANK",
]


# ------------------------------------------------------------------
# Pure calculation helpers (unit-tested)
# ------------------------------------------------------------------
def compute_pivots(high: float, low: float, close: float) -> dict:
    """Compute Classic & Camarilla intraday pivot points from previous session H/L/C."""
    p = (high + low + close) / 3.0
    rng = high - low
    return {
        "p": p,
        "r1": 2 * p - low,
        "s1": 2 * p - high,
        "r2": p + rng,
        "s2": p - rng,
        "r3": high + 2 * (p - low),
        "s3": low - 2 * (high - p),
        "cam_r3": close + rng * 1.1 / 4.0,
        "cam_r4": close + rng * 1.1 / 2.0,
        "cam_s3": close - rng * 1.1 / 4.0,
        "cam_s4": close - rng * 1.1 / 2.0,
        "pdh": high,
        "pdl": low,
        "pdc": close,
        "range_pct": (rng / close * 100.0) if close > 0 else 0.0,
    }


def calculate_mis_net(buy_price: float, sell_price: float, qty: int) -> dict:
    """Compute Zerodha Equity Intraday (MIS) charges (no DP charge)."""
    buy_val = buy_price * qty
    sell_val = sell_price * qty
    turnover = buy_val + sell_val

    brokerage = min(20.0, buy_val * 0.0003) + min(20.0, sell_val * 0.0003)
    stt = round(sell_val * 0.00025)          # 0.025% sell side only
    exch_txn = turnover * 0.0000297          # NSE intraday
    sebi = turnover * 0.000001               # Rs 10 / crore
    stamp_duty = round(buy_val * 0.00003)    # 0.003% buy side only
    gst = 0.18 * (brokerage + exch_txn + sebi)
    total_charges = brokerage + stt + exch_txn + sebi + stamp_duty + gst

    gross_pnl = sell_val - buy_val
    net_pnl = gross_pnl - total_charges
    breakeven = (buy_val + total_charges) / qty if qty > 0 else 0.0

    return {
        "buy_val": buy_val,
        "sell_val": sell_val,
        "turnover": turnover,
        "brokerage": brokerage,
        "stt": stt,
        "exch_txn": exch_txn,
        "sebi": sebi,
        "stamp_duty": stamp_duty,
        "gst": gst,
        "total_charges": total_charges,
        "gross_pnl": gross_pnl,
        "net_pnl": net_pnl,
        "breakeven": breakeven,
    }


def calculate_position_size(
    capital: float,
    risk_pct: float,
    entry: float,
    stoploss: float,
    target: float | None = None,
) -> dict:
    """Calculate max intraday position size from account capital & risk %."""
    per_share_risk = abs(entry - stoploss)
    if per_share_risk <= 0:
        raise ValueError("Entry and stoploss cannot be equal.")

    direction = "LONG" if entry > stoploss else "SHORT"
    max_risk_amt = capital * (risk_pct / 100.0)
    qty = int(max_risk_amt // per_share_risk)
    capital_used = qty * entry
    actual_risk = qty * per_share_risk

    res = {
        "direction": direction,
        "qty": qty,
        "per_share_risk": per_share_risk,
        "max_risk_amt": max_risk_amt,
        "actual_risk": actual_risk,
        "capital_used": capital_used,
        "target": target,
        "reward": None,
        "rr_ratio": None,
        "mis_net_target": None,
    }

    if target is not None and qty > 0:
        per_share_reward = (target - entry) if direction == "LONG" else (entry - target)
        res["reward"] = per_share_reward * qty
        res["rr_ratio"] = per_share_reward / per_share_risk
        buy_p, sell_p = (entry, target) if direction == "LONG" else (target, entry)
        res["mis_net_target"] = calculate_mis_net(buy_p, sell_p, qty)["net_pnl"]

    return res


def _load_ijournal() -> list[dict]:
    if not IJOURNAL_FILE.exists():
        return []
    try:
        data = json.loads(IJOURNAL_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_ijournal(entries: list[dict]) -> None:
    IJOURNAL_FILE.write_text(json.dumps(entries, indent=2), encoding="utf-8")


# ------------------------------------------------------------------
# Commands
# ------------------------------------------------------------------
def cmd_levels(args: list[str]) -> None:
    """Usage: levels <SYMBOL>"""
    if not args:
        console.print("[yellow]Usage:[/yellow] levels <SYMBOL>  [dim](e.g. levels RELIANCE | levels CARLINDIA)[/dim]")
        return

    sym = normalize_symbol(args[0])
    resolved = _run_kite_json(["market", "resolve", sym])
    if not isinstance(resolved, dict) or not (resolved.get("matches") or []):
        console.print(f"[dim]Could not resolve '{sym}'.[/dim]")
        return
    token = resolved["matches"][0].get("instrument_token")

    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=15)
    daily = _run_kite_json([
        "historical", "candles",
        "--instrument-token", str(token),
        "--interval", "day",
        "--from", start_dt.strftime("%Y-%m-%d 00:00:00"),
        "--to", end_dt.strftime("%Y-%m-%d 23:59:59"),
    ])
    candles = (daily.get("candles") or []) if isinstance(daily, dict) else []
    if not candles:
        console.print(f"[dim]No daily candles found for {sym}.[/dim]")
        return

    last_bar = candles[-1]
    prev_date = str(last_bar[0])[:10]
    piv = compute_pivots(to_float(last_bar[2]), to_float(last_bar[3]), to_float(last_bar[4]))

    # Opening Range Breakout (15m / 30m) from latest intraday session
    orb_rows = []
    intra = _run_kite_json([
        "historical", "candles",
        "--instrument-token", str(token),
        "--interval", "15minute",
        "--from", (end_dt - timedelta(days=5)).strftime("%Y-%m-%d 00:00:00"),
        "--to", end_dt.strftime("%Y-%m-%d 23:59:59"),
    ])
    i_bars = (intra.get("candles") or []) if isinstance(intra, dict) else []
    if i_bars:
        latest_day = str(i_bars[-1][0])[:10]
        day_bars = [b for b in i_bars if str(b[0])[:10] == latest_day]
        if day_bars:
            orb15 = day_bars[0]
            orb_rows.append(("ORB 15m (H/L)", f"{fmt_inr(orb15[2])} / {fmt_inr(orb15[3])}"))
        if len(day_bars) >= 2:
            h30 = max(to_float(day_bars[0][2]), to_float(day_bars[1][2]))
            l30 = min(to_float(day_bars[0][3]), to_float(day_bars[1][3]))
            orb_rows.append(("ORB 30m (H/L)", f"{fmt_inr(h30)} / {fmt_inr(l30)}"))

    render_compact_card(
        f"Intraday Key Levels | {sym} (base: {prev_date})",
        [
            ("PDH / PDL / PDC", f"{fmt_inr(piv['pdh'])} / {fmt_inr(piv['pdl'])} / {fmt_inr(piv['pdc'])}"),
            ("Prev Day Range", f"{piv['range_pct']:.2f}%"),
            ("Classic R3 / R2 / R1", f"{fmt_inr(piv['r3'])} / {fmt_inr(piv['r2'])} / {fmt_inr(piv['r1'])}"),
            ("Pivot Point (P)", f"[bold]{fmt_inr(piv['p'])}[/bold]"),
            ("Classic S1 / S2 / S3", f"{fmt_inr(piv['s1'])} / {fmt_inr(piv['s2'])} / {fmt_inr(piv['s3'])}"),
            ("Camarilla R4 / R3", f"{fmt_inr(piv['cam_r4'])} / {fmt_inr(piv['cam_r3'])}"),
            ("Camarilla S3 / S4", f"{fmt_inr(piv['cam_s3'])} / {fmt_inr(piv['cam_s4'])}"),
            *orb_rows,
        ],
    )
    console.print("  [dim]Classic & Camarilla pivots computed from latest completed session.[/dim]")


def cmd_mis_pnl(args: list[str]) -> None:
    """Usage: mis-pnl <buy_price> <sell_price> <qty>"""
    if len(args) < 3:
        console.print(
            "[yellow]Usage:[/yellow] mis-pnl <buy_price> <sell_price> <qty>\n"
            "[dim]Example: mis-pnl 1500 1530 20[/dim]"
        )
        return
    try:
        buy_p = float(args[0])
        sell_p = float(args[1])
        qty = int(args[2])
    except ValueError:
        console.print("[red]Invalid numbers. Example: mis-pnl 1500 1530 20[/red]")
        return
    if buy_p <= 0 or sell_p <= 0 or qty <= 0:
        console.print("[red]Prices and quantity must be positive.[/red]")
        return

    res = calculate_mis_net(buy_p, sell_p, qty)
    roi = (res["net_pnl"] / res["buy_val"] * 100.0) if res["buy_val"] > 0 else 0.0
    render_compact_card(
        f"Intraday MIS Charges | {qty} sh",
        [
            ("Buy / Sell Value", f"{fmt_inr(res['buy_val'])} / {fmt_inr(res['sell_val'])}"),
            ("Gross P&L", fmt_pnl(res["gross_pnl"])),
            ("Brokerage (min ₹20/leg)", fmt_inr(res["brokerage"])),
            ("STT (0.025% sell)", fmt_inr(res["stt"])),
            ("Exch + SEBI + GST", fmt_inr(res["exch_txn"] + res["sebi"] + res["gst"])),
            ("Stamp Duty (0.003% buy)", fmt_inr(res["stamp_duty"])),
            ("DP Charge", "₹0.00 (intraday)"),
            ("Total Charges", fmt_inr(res["total_charges"])),
            ("Net P&L (pre-tax)", f"[bold]{fmt_pnl(res['net_pnl'])}[/bold] ({fmt_pct(roi)})"),
            ("Breakeven Price", fmt_inr(res["breakeven"])),
        ],
    )


def cmd_risk(args: list[str]) -> None:
    """Usage: risk <capital> <risk_pct> <entry> <stoploss> [target]"""
    if len(args) < 4:
        console.print(
            "[yellow]Usage:[/yellow] risk <capital> <risk_pct> <entry> <stoploss> [target]\n"
            "[dim]Example: risk 50000 1 1500 1485 1530[/dim]"
        )
        return
    try:
        capital = float(args[0])
        risk_pct = float(args[1])
        entry = float(args[2])
        sl = float(args[3])
        target = float(args[4]) if len(args) >= 5 else None
    except ValueError:
        console.print("[red]Invalid numbers. Example: risk 50000 1 1500 1485 1530[/red]")
        return

    if capital <= 0 or risk_pct <= 0 or entry <= 0 or sl <= 0:
        console.print("[red]All inputs must be positive.[/red]")
        return

    try:
        res = calculate_position_size(capital, risk_pct, entry, sl, target)
    except ValueError as err:
        console.print(f"[red]{err}[/red]")
        return

    rows = [
        ("Direction", f"[bold green]{res['direction']}[/bold green]" if res["direction"] == "LONG" else f"[bold red]{res['direction']}[/bold red]"),
        ("Entry / Stop Loss", f"{fmt_inr(entry)} / {fmt_inr(sl)}"),
        ("Risk / Share", fmt_inr(res["per_share_risk"])),
        ("Max Risk Budget", f"{fmt_inr(res['max_risk_amt'])} ({risk_pct:.2f}%)"),
        ("Position Size", f"[bold]{res['qty']} share(s)[/bold]"),
        ("Capital Required (1x)", fmt_inr(res["capital_used"])),
        ("Actual Risk", fmt_inr(res["actual_risk"])),
    ]
    if target is not None and res["rr_ratio"] is not None:
        rows.extend([
            ("Target", fmt_inr(target)),
            ("Gross Reward", fmt_pnl(res["reward"])),
            ("Risk : Reward", f"[bold]1 : {res['rr_ratio']:.2f}[/bold]"),
            ("MIS Net @ Target", fmt_pnl(res["mis_net_target"])),
        ])
    render_compact_card("Intraday Position Sizer", rows)


def cmd_scan(args: list[str]) -> None:
    """Usage: scan [watch|nifty]"""
    mode = args[0].lower() if args else "nifty"
    if mode == "watch":
        syms = _load_watchlist()
        if not syms:
            console.print("[dim]Watchlist is empty. Add symbols with 'watch add RELIANCE' or run 'scan nifty'.[/dim]")
            return
        label = "Watchlist"
    else:
        syms = DEFAULT_SCAN_BASKET
        label = "Liquid Preset"

    data = _run_kite_json(["market", "quote", *syms])
    if not isinstance(data, dict) or not data:
        return

    rows = []
    for sym in syms:
        q = data.get(sym)
        if not isinstance(q, dict):
            continue
        ohlc = q.get("ohlc") or {}
        ltp = to_float(q.get("last_price"))
        op = to_float(ohlc.get("open"))
        hi = to_float(ohlc.get("high"))
        lo = to_float(ohlc.get("low"))
        prev = to_float(ohlc.get("close"))
        if ltp <= 0 or prev <= 0:
            continue
        chg_pct = (ltp - prev) / prev * 100.0
        gap_pct = (op - prev) / prev * 100.0 if op > 0 else 0.0
        rng_pos = ((ltp - lo) / (hi - lo) * 100.0) if hi > lo else 50.0
        rows.append((sym.split(":", 1)[-1], ltp, chg_pct, gap_pct, rng_pos, to_int(q.get("volume"))))

    if not rows:
        console.print("[dim]No quote rows returned.[/dim]")
        return

    rows.sort(key=lambda r: abs(r[2]), reverse=True)
    table = Table(title=f"IPOQuant v3 | Intraday Scanner ({label})", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Symbol", style="cyan", no_wrap=True)
    table.add_column("LTP", justify="right", no_wrap=True)
    table.add_column("Chg %", justify="right", no_wrap=True)
    table.add_column("Gap %", justify="right", no_wrap=True)
    table.add_column("Day Pos", justify="right", no_wrap=True)
    if console.width >= 76:
        table.add_column("Volume", justify="right", no_wrap=True)

    for sym, ltp, chg_pct, gap_pct, rng_pos, vol in rows:
        pos_txt = f"[green]{rng_pos:.0f}%[/green]" if rng_pos >= 75 else (f"[red]{rng_pos:.0f}%[/red]" if rng_pos <= 25 else f"{rng_pos:.0f}%")
        row = [sym, fmt_inr(ltp), fmt_pct(chg_pct), fmt_pct(gap_pct), pos_txt]
        if console.width >= 76:
            row.append(f"{vol:,}")
        table.add_row(*row)
    console.print(table)
    console.print("  [dim]Day Pos: 100% = at day high, 0% = at day low | Sorted by biggest move.[/dim]")


def cmd_plan(args: list[str]) -> None:
    """Usage: plan <SYM> <CAPITAL> <RISK_PCT> <ENTRY> <SL> [TARGET]"""
    if len(args) < 5:
        console.print(
            "[yellow]Usage:[/yellow] plan <SYM> <CAPITAL> <RISK_PCT> <ENTRY> <SL> [TARGET]\n"
            "[dim]Example: plan RELIANCE 50000 1 1250 1235 1280  (combines levels + risk + MIS margin)[/dim]"
        )
        return
    sym = args[0]
    try:
        capital = float(args[1])
        risk_pct = float(args[2])
        entry = float(args[3])
        sl = float(args[4])
        target = float(args[5]) if len(args) >= 6 else None
        sz = calculate_position_size(capital, risk_pct, entry, sl, target)
    except ValueError as err:
        console.print(f"[red]Invalid input:[/red] {err}")
        return

    cmd_levels([sym])
    risk_args = [str(capital), str(risk_pct), str(entry), str(sl)]
    if target is not None:
        risk_args.append(str(target))
    cmd_risk(risk_args)
    if sz["qty"] > 0:
        side = "BUY" if sz["direction"] == "LONG" else "SELL"
        cmd_preview_margin([side, sym, str(sz["qty"]), str(entry), "MIS"])
    console.print("  [dim]Pre-trade checklist only — no order placed. MIS auto-squares off around ~15:20 IST.[/dim]")


def cmd_ijournal(args: list[str]) -> None:
    """Usage: ijournal [list|add|close|summary|rm]"""
    entries = _load_ijournal()
    action = args[0].lower() if args else "list"

    if action == "add":
        if len(args) < 6:
            console.print(
                "[yellow]Usage:[/yellow] ijournal add <SYM> <LONG|SHORT> <QTY> <ENTRY> <SL> [SETUP]\n"
                "[dim]Example: ijournal add INFY LONG 10 1500 1485 ORB[/dim]"
            )
            return
        try:
            sym = args[1].upper()
            direction = args[2].upper()
            qty = int(args[3])
            entry = float(args[4])
            sl = float(args[5])
            setup = " ".join(args[6:]).strip().upper() or "GENERAL"
        except ValueError:
            console.print("[red]Invalid numbers.[/red]")
            return
        if direction not in {"LONG", "SHORT"} or qty <= 0 or entry <= 0 or sl <= 0 or entry == sl:
            console.print("[red]Invalid trade parameters.[/red]")
            return

        new_id = max((to_int(e.get("id")) for e in entries), default=0) + 1
        rec = {
            "id": new_id,
            "date": date.today().isoformat(),
            "symbol": sym,
            "direction": direction,
            "qty": qty,
            "entry": entry,
            "sl": sl,
            "setup": setup,
            "status": "open",
            "exit_price": None,
            "pnl": None,
            "r_multiple": None,
        }
        entries.append(rec)
        _save_ijournal(entries)
        console.print(f"[green]Logged #{new_id}:[/green] {direction} {qty} {sym} @ {fmt_inr(entry)} (SL {fmt_inr(sl)}, {setup})")
        return

    if action == "close":
        if len(args) < 3:
            console.print("[yellow]Usage:[/yellow] ijournal close <ID> <EXIT_PRICE>")
            return
        try:
            tid = int(args[1])
            exit_p = float(args[2])
        except ValueError:
            console.print("[red]Invalid ID or exit price.[/red]")
            return
        match = next((e for e in entries if to_int(e.get("id")) == tid), None)
        if not match:
            console.print(f"[dim]Entry #{tid} not found.[/dim]")
            return
        entry = to_float(match["entry"])
        sl = to_float(match["sl"])
        qty = to_int(match["qty"])
        direction = match["direction"]
        pnl = (exit_p - entry) * qty if direction == "LONG" else (entry - exit_p) * qty
        risk_amt = abs(entry - sl) * qty
        r_mult = (pnl / risk_amt) if risk_amt > 0 else 0.0
        match["status"] = "closed"
        match["exit_price"] = exit_p
        match["pnl"] = round(pnl, 2)
        match["r_multiple"] = round(r_mult, 2)
        _save_ijournal(entries)
        console.print(f"[green]Closed #{tid}:[/green] {fmt_pnl(pnl)} ({r_mult:+.2f}R)")
        return

    if action in {"rm", "remove", "del"}:
        if len(args) < 2:
            console.print("[yellow]Usage:[/yellow] ijournal rm <ID>")
            return
        try:
            tid = int(args[1])
        except ValueError:
            console.print("[red]Invalid ID.[/red]")
            return
        nxt = [e for e in entries if to_int(e.get("id")) != tid]
        if len(nxt) == len(entries):
            console.print(f"[dim]Entry #{tid} not found.[/dim]")
            return
        _save_ijournal(nxt)
        console.print(f"[yellow]Removed #{tid}.[/yellow]")
        return

    if action == "summary":
        closed = [e for e in entries if e.get("status") == "closed" and e.get("pnl") is not None]
        wins = [e for e in closed if to_float(e["pnl"]) > 0]
        total_pnl = sum(to_float(e["pnl"]) for e in closed)
        avg_r = (sum(to_float(e.get("r_multiple")) for e in closed) / len(closed)) if closed else 0.0
        win_rate = (len(wins) / len(closed) * 100.0) if closed else 0.0

        render_compact_card(
            "Intraday Setup Journal Summary",
            [
                ("Total / Open / Closed", f"{len(entries)} / {len(entries) - len(closed)} / {len(closed)}"),
                ("Win Rate", f"{win_rate:.1f}% ({len(wins)}/{len(closed)})" if closed else "-"),
                ("Avg R-Multiple", f"{avg_r:+.2f}R" if closed else "-"),
                ("Realised Gross P&L", fmt_pnl(total_pnl) if closed else "-"),
            ],
        )
        by_setup: dict[str, list[float]] = defaultdict(list)
        for e in closed:
            by_setup[str(e.get("setup", "GENERAL"))].append(to_float(e["pnl"]))
        if by_setup:
            st = Table(title="P&L by Setup", title_style="bold cyan", box=box.ROUNDED)
            st.add_column("Setup", style="cyan")
            st.add_column("Trades", justify="right")
            st.add_column("Win %", justify="right")
            st.add_column("Gross P&L", justify="right")
            for setup, pnls in sorted(by_setup.items()):
                wr = sum(1 for x in pnls if x > 0) / len(pnls) * 100.0
                st.add_row(setup, str(len(pnls)), f"{wr:.0f}%", fmt_pnl(sum(pnls)))
            console.print(st)
        return

    if not entries:
        console.print("[dim]Intraday journal is empty. Add one: ijournal add INFY LONG 10 1500 1485 ORB[/dim]")
        return

    table = Table(title="IPOQuant v3 | Intraday Setup Journal", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("ID", style="dim", justify="right", no_wrap=True)
    table.add_column("Date", style="dim", no_wrap=True)
    table.add_column("Symbol", style="cyan", no_wrap=True)
    table.add_column("Dir", no_wrap=True)
    table.add_column("Setup", style="dim", no_wrap=True)
    table.add_column("Qty", justify="right", no_wrap=True)
    table.add_column("Entry", justify="right", no_wrap=True)
    table.add_column("P&L / R", justify="right", no_wrap=True)
    for e in entries:
        pnl_r = f"{fmt_pnl(e['pnl'])} ({to_float(e.get('r_multiple')):+.2f}R)" if e.get("pnl") is not None else "[yellow]OPEN[/yellow]"
        table.add_row(
            str(e["id"]),
            str(e.get("date", "-")),
            str(e.get("symbol", "-")),
            str(e.get("direction", "-")),
            str(e.get("setup", "-")),
            str(e.get("qty", "-")),
            fmt_inr(e.get("entry")),
            pnl_r,
        )
    console.print(table)
