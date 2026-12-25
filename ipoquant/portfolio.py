import csv
import json
import subprocess
from datetime import datetime

from kiteconnect.exceptions import PermissionException
from rich import box
from rich.table import Table

from .config import EXPORTS_DIR, WATCHLIST_FILE, clean_kite_env, find_kite_cli
from .formatting import (
    console,
    fmt_inr,
    fmt_pct,
    fmt_pnl,
    fmt_side,
    fmt_status,
    fmt_time,
    normalize_symbol,
    render_compact_card,
    to_float,
    to_int,
)


def _load_watchlist() -> list[str]:
    if not WATCHLIST_FILE.exists():
        return []
    try:
        data = json.loads(WATCHLIST_FILE.read_text(encoding="utf-8"))
        return [str(x).upper() for x in data if isinstance(x, str)] if isinstance(data, list) else []
    except Exception:
        return []


def _save_watchlist(items: list[str]) -> None:
    WATCHLIST_FILE.write_text(json.dumps(items, indent=2), encoding="utf-8")


def _fetch_quotes_via_kite_cli(instruments: list[str]) -> dict | None:
    """Fallback to official free Kite CLI `kite market quote --json` (uses built-in mobile key)."""
    exe = find_kite_cli()
    if not exe:
        return None
    try:
        proc = subprocess.run(
            [exe, "market", "quote", *instruments, "--json"],
            env=clean_kite_env(),
            capture_output=True,
            text=True,
            timeout=15,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return None
        parsed = json.loads(proc.stdout)
        return parsed if isinstance(parsed, dict) else None
    except Exception:
        return None


def fetch_quotes_with_fallback(session, instruments: list[str]) -> tuple[dict | None, str]:
    """Return (quotes_dict, source_label) where source_label is 'kiteconnect', 'kite-cli', or 'unavailable'."""
    if session.is_authenticated:
        try:
            data = session.kite.quote(instruments)
            if isinstance(data, dict):
                return data, "kiteconnect"
        except PermissionException:
            pass

    cli_data = _fetch_quotes_via_kite_cli(instruments)
    if cli_data:
        return cli_data, "kite-cli"
    return None, "unavailable"


def cmd_dashboard(kite) -> None:
    profile = kite.profile()
    holdings = kite.holdings()
    positions = kite.positions()
    funds = kite.margins("equity")
    orders = kite.orders()

    net_positions = positions.get("net", [])
    available_cash = to_float(funds.get("available", {}).get("cash"))
    holdings_value = sum(
        to_float(h.get("last_price")) * (to_int(h.get("quantity")) + to_int(h.get("t1_quantity")))
        for h in holdings
    )
    holdings_pnl = sum(to_float(h.get("pnl")) for h in holdings)
    positions_pnl = sum(to_float(p.get("pnl")) for p in net_positions)

    table = Table(
        title="IPOQuant | Zerodha Dashboard",
        title_style="bold cyan",
        box=box.ROUNDED,
    )
    table.add_column("Parameter", style="cyan")
    table.add_column("Value", style="white")

    table.add_row("Connection", "[bold green]CONNECTED[/bold green]")
    table.add_row("Account Holder", str(profile.get("user_name", "-")))
    table.add_row("User ID", str(profile.get("user_id", "-")))
    table.add_row("Broker", str(profile.get("broker", "-")))
    table.add_row("Holdings", str(len(holdings)))
    table.add_row("Holdings Value", fmt_inr(holdings_value))
    table.add_row("Holdings P&L", fmt_pnl(holdings_pnl))
    table.add_row("Net Positions", str(len(net_positions)))
    table.add_row("Positions P&L", fmt_pnl(positions_pnl))
    table.add_row("Today's Orders", str(len(orders)))
    table.add_row("Available Cash", f"[green]{fmt_inr(available_cash)}[/green]")
    table.add_row("Execution Mode", "[yellow]READ ONLY[/yellow]")

    console.print(table)


def cmd_holdings(kite) -> None:
    holdings = kite.holdings()
    if not holdings:
        console.print("[dim]No holdings found.[/dim]")
        return

    items = sorted(holdings, key=lambda x: x.get("tradingsymbol", ""))
    total_invested = 0.0
    total_current = 0.0
    total_pnl = 0.0

    rows = []
    for h in items:
        qty = to_int(h.get("quantity")) + to_int(h.get("t1_quantity"))
        avg = to_float(h.get("average_price"))
        ltp = to_float(h.get("last_price"))
        invested = avg * qty
        current = ltp * qty
        pnl = to_float(h.get("pnl")) if h.get("pnl") is not None else (current - invested)
        pnl_pct = (pnl / invested * 100) if invested > 0 else 0.0
        day_pct = to_float(h.get("day_change_percentage"))

        total_invested += invested
        total_current += current
        total_pnl += pnl
        rows.append((
            str(h.get("tradingsymbol", "-")),
            str(h.get("exchange", "-")),
            qty,
            avg,
            ltp,
            current,
            pnl,
            pnl_pct,
            day_pct,
        ))

    if console.width < 105:
        console.print("[bold cyan]IPOQuant | Holdings[/bold cyan]")
        for sym, exch, qty, avg, ltp, current, pnl, pnl_pct, day_pct in rows:
            render_compact_card(
                f"{sym} ({exch})",
                [
                    ("Qty", str(qty)),
                    ("Avg Price", fmt_inr(avg)),
                    ("LTP", fmt_inr(ltp)),
                    ("Value", fmt_inr(current)),
                    ("P&L", f"{fmt_pnl(pnl)} ({fmt_pct(pnl_pct)})"),
                    ("Day Chg", fmt_pct(day_pct)),
                ],
            )
    else:
        table = Table(title="IPOQuant | Holdings", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("Symbol", style="cyan", no_wrap=True)
        table.add_column("Exch", style="dim", no_wrap=True)
        table.add_column("Qty", justify="right", no_wrap=True)
        table.add_column("Avg Price", justify="right", no_wrap=True)
        table.add_column("LTP", justify="right", no_wrap=True)
        table.add_column("Value", justify="right", no_wrap=True)
        table.add_column("P&L", justify="right", no_wrap=True)
        table.add_column("P&L %", justify="right", no_wrap=True)
        table.add_column("Day %", justify="right", no_wrap=True)

        for sym, exch, qty, avg, ltp, current, pnl, pnl_pct, day_pct in rows:
            table.add_row(
                sym,
                exch,
                str(qty),
                fmt_inr(avg),
                fmt_inr(ltp),
                fmt_inr(current),
                fmt_pnl(pnl),
                fmt_pct(pnl_pct),
                fmt_pct(day_pct),
            )
        console.print(table)

    total_pnl_pct = (total_pnl / total_invested * 100) if total_invested > 0 else 0.0
    console.print(
        f"  [dim]Invested:[/dim] {fmt_inr(total_invested)}   "
        f"[dim]Current:[/dim] {fmt_inr(total_current)}   "
        f"[dim]Total P&L:[/dim] {fmt_pnl(total_pnl)} ({fmt_pct(total_pnl_pct)})"
    )


def cmd_funds(kite) -> None:
    margins = kite.margins()
    if not isinstance(margins, dict) or not margins:
        console.print("[dim]No margin data available.[/dim]")
        return

    found = False
    for segment, data in margins.items():
        if not isinstance(data, dict) or not data.get("enabled", True):
            continue
        found = True
        avail = data.get("available", {}) or {}
        util = data.get("utilised", {}) or {}

        table = Table(
            title=f"IPOQuant | Funds ({segment.title()})",
            title_style="bold cyan",
            box=box.ROUNDED,
        )
        table.add_column("Field", style="cyan")
        table.add_column("Amount", justify="right", no_wrap=True)

        table.add_row("Available Cash", fmt_inr(avail.get("cash")))
        table.add_row("Opening Balance", fmt_inr(avail.get("opening_balance")))
        table.add_row("Collateral", fmt_inr(avail.get("collateral")))
        table.add_row("Intraday Payin", fmt_inr(avail.get("intraday_payin")))
        table.add_row("Adhoc Margin", fmt_inr(avail.get("adhoc_margin")))
        table.add_row("Live Balance", fmt_inr(avail.get("live_balance")))
        table.add_row("Utilised Debits", fmt_inr(util.get("debits")))
        table.add_row("Net Available", f"[bold green]{fmt_inr(data.get('net'))}[/bold green]")
        console.print(table)

    if not found:
        console.print("[dim]No enabled fund segments found.[/dim]")


def _render_positions_table(title: str, rows: list) -> float:
    items = sorted(rows, key=lambda x: x.get("tradingsymbol", ""))
    total_pnl = sum(to_float(p.get("pnl")) for p in items)

    if console.width < 105:
        console.print(f"[bold cyan]{title}[/bold cyan]")
        for p in items:
            render_compact_card(
                f"{p.get('tradingsymbol', '-')} ({p.get('exchange', '-')} | {p.get('product', '-')})",
                [
                    ("Qty", str(to_int(p.get("quantity")))),
                    ("Avg Price", fmt_inr(p.get("average_price"))),
                    ("LTP", fmt_inr(p.get("last_price"))),
                    ("Realised", fmt_pnl(p.get("realised"))),
                    ("Unrealised", fmt_pnl(p.get("unrealised"))),
                    ("P&L", fmt_pnl(p.get("pnl"))),
                ],
            )
        return total_pnl

    table = Table(title=title, title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Symbol", style="cyan", no_wrap=True)
    table.add_column("Exch", style="dim", no_wrap=True)
    table.add_column("Product", style="dim", no_wrap=True)
    table.add_column("Qty", justify="right", no_wrap=True)
    table.add_column("Avg Price", justify="right", no_wrap=True)
    table.add_column("LTP", justify="right", no_wrap=True)
    table.add_column("Realised", justify="right", no_wrap=True)
    table.add_column("Unrealised", justify="right", no_wrap=True)
    table.add_column("P&L", justify="right", no_wrap=True)

    for p in items:
        table.add_row(
            str(p.get("tradingsymbol", "-")),
            str(p.get("exchange", "-")),
            str(p.get("product", "-")),
            str(to_int(p.get("quantity"))),
            fmt_inr(p.get("average_price")),
            fmt_inr(p.get("last_price")),
            fmt_pnl(p.get("realised")),
            fmt_pnl(p.get("unrealised")),
            fmt_pnl(p.get("pnl")),
        )
    console.print(table)
    return total_pnl


def cmd_positions(kite) -> None:
    positions = kite.positions()
    net = positions.get("net", [])
    day = positions.get("day", [])

    if not net and not day:
        console.print("[dim]No open or intraday positions.[/dim]")
        return

    if net:
        net_pnl = _render_positions_table("IPOQuant | Net Positions", net)
        console.print(f"  [dim]Net Positions P&L:[/dim] {fmt_pnl(net_pnl)}")
    if day:
        day_pnl = _render_positions_table("IPOQuant | Day Positions", day)
        console.print(f"  [dim]Day Positions P&L:[/dim] {fmt_pnl(day_pnl)}")


def cmd_orders(kite) -> None:
    orders = kite.orders()
    if not orders:
        console.print("[dim]No orders placed today.[/dim]")
        return

    ordered = sorted(orders, key=lambda x: str(x.get("order_timestamp", "")), reverse=True)
    if console.width < 105:
        console.print("[bold cyan]IPOQuant | Today's Orders[/bold cyan]")
        for o in ordered:
            filled = to_int(o.get("filled_quantity"))
            qty = to_int(o.get("quantity"))
            price = to_float(o.get("average_price")) or to_float(o.get("price"))
            price_str = fmt_inr(price) if price > 0 else "MKT"
            render_compact_card(
                f"{o.get('tradingsymbol', '-')} | {fmt_status(o.get('status'))}",
                [
                    ("Time", fmt_time(o.get("order_timestamp"))),
                    ("Order ID", str(o.get("order_id", "-"))),
                    ("Side / Type", f"{fmt_side(o.get('transaction_type'))} {o.get('order_type', '-')} ({o.get('product', '-')})"),
                    ("Qty", f"{filled}/{qty}"),
                    ("Price", price_str),
                ],
            )
    else:
        table = Table(title="IPOQuant | Today's Orders", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("Time", style="dim", no_wrap=True)
        table.add_column("Order ID", style="dim", no_wrap=True)
        table.add_column("Symbol", style="cyan", no_wrap=True)
        table.add_column("Side", no_wrap=True)
        table.add_column("Type", style="dim", no_wrap=True)
        table.add_column("Product", style="dim", no_wrap=True)
        table.add_column("Qty", justify="right", no_wrap=True)
        table.add_column("Price", justify="right", no_wrap=True)
        table.add_column("Status", no_wrap=True)

        for o in ordered:
            filled = to_int(o.get("filled_quantity"))
            qty = to_int(o.get("quantity"))
            price = to_float(o.get("average_price")) or to_float(o.get("price"))
            price_str = fmt_inr(price) if price > 0 else "MKT"
            table.add_row(
                fmt_time(o.get("order_timestamp")),
                str(o.get("order_id", "-")),
                str(o.get("tradingsymbol", "-")),
                fmt_side(o.get("transaction_type")),
                str(o.get("order_type", "-")),
                str(o.get("product", "-")),
                f"{filled}/{qty}",
                price_str,
                fmt_status(o.get("status")),
            )
        console.print(table)
    console.print(f"  [dim]Total Orders:[/dim] {len(orders)}")


def cmd_order_history(kite, args: list[str]) -> None:
    if not args:
        console.print("[yellow]Usage:[/yellow] order-history <ORDER_ID>")
        return
    order_id = args[0]
    history = kite.order_history(order_id)
    if not history:
        console.print(f"[dim]No history found for order {order_id}.[/dim]")
        return

    table = Table(title=f"IPOQuant | Order History ({order_id})", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Time", style="dim", no_wrap=True)
    table.add_column("Status", no_wrap=True)
    table.add_column("Qty", justify="right", no_wrap=True)
    table.add_column("Price", justify="right", no_wrap=True)
    table.add_column("Message")

    for h in history:
        filled = to_int(h.get("filled_quantity"))
        qty = to_int(h.get("quantity"))
        price = to_float(h.get("average_price")) or to_float(h.get("price"))
        table.add_row(
            fmt_time(h.get("order_timestamp")),
            fmt_status(h.get("status")),
            f"{filled}/{qty}",
            fmt_inr(price) if price > 0 else "MKT",
            str(h.get("status_message") or "-"),
        )
    console.print(table)


def cmd_trades(kite) -> None:
    trades = kite.trades()
    if not trades:
        console.print("[dim]No trades executed today.[/dim]")
        return

    buy_value = 0.0
    sell_value = 0.0
    ordered = sorted(trades, key=lambda x: str(x.get("fill_timestamp", "")), reverse=True)
    parsed_trades = []

    for t in ordered:
        qty = to_int(t.get("quantity"))
        price = to_float(t.get("average_price"))
        value = qty * price
        side = (t.get("transaction_type") or "").upper()
        if side == "BUY":
            buy_value += value
        elif side == "SELL":
            sell_value += value
        parsed_trades.append((t, side, qty, price, value))

    if console.width < 108:
        console.print("[bold cyan]IPOQuant | Executed Trades[/bold cyan]")
        for t, side, qty, price, value in parsed_trades:
            render_compact_card(
                f"{t.get('tradingsymbol', '-')} | {fmt_side(side)}",
                [
                    ("Time", fmt_time(t.get("fill_timestamp"))),
                    ("Trade ID", str(t.get("trade_id", "-"))),
                    ("Order ID", str(t.get("order_id", "-"))),
                    ("Product", str(t.get("product", "-"))),
                    ("Qty @ Price", f"{qty} @ {fmt_inr(price)}"),
                    ("Value", fmt_inr(value)),
                ],
            )
    else:
        table = Table(title="IPOQuant | Executed Trades", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("Time", style="dim", no_wrap=True)
        table.add_column("Trade ID", style="dim", no_wrap=True)
        table.add_column("Order ID", style="dim", no_wrap=True)
        table.add_column("Symbol", style="cyan", no_wrap=True)
        table.add_column("Side", no_wrap=True)
        table.add_column("Product", style="dim", no_wrap=True)
        table.add_column("Qty", justify="right", no_wrap=True)
        table.add_column("Avg Price", justify="right", no_wrap=True)
        table.add_column("Value", justify="right", no_wrap=True)

        for t, side, qty, price, value in parsed_trades:
            table.add_row(
                fmt_time(t.get("fill_timestamp")),
                str(t.get("trade_id", "-")),
                str(t.get("order_id", "-")),
                str(t.get("tradingsymbol", "-")),
                fmt_side(side),
                str(t.get("product", "-")),
                str(qty),
                fmt_inr(price),
                fmt_inr(value),
            )
        console.print(table)
    console.print(
        f"  [dim]Trades:[/dim] {len(trades)}   "
        f"[dim]Buy:[/dim] [green]{fmt_inr(buy_value)}[/green]   "
        f"[dim]Sell:[/dim] [red]{fmt_inr(sell_value)}[/red]   "
        f"[dim]Turnover:[/dim] {fmt_inr(buy_value + sell_value)}"
    )


def cmd_pnl(kite) -> None:
    holdings = kite.holdings()
    positions = kite.positions()
    net = positions.get("net", [])
    day = positions.get("day", [])

    holdings_invested = 0.0
    holdings_current = 0.0
    holdings_pnl = 0.0
    holdings_day_pnl = 0.0

    for h in holdings:
        qty = to_int(h.get("quantity")) + to_int(h.get("t1_quantity"))
        avg = to_float(h.get("average_price"))
        ltp = to_float(h.get("last_price"))
        close = to_float(h.get("close_price"))
        invested = avg * qty
        current = ltp * qty

        holdings_invested += invested
        holdings_current += current
        holdings_pnl += to_float(h.get("pnl")) if h.get("pnl") is not None else (current - invested)
        if close > 0:
            holdings_day_pnl += (ltp - close) * qty
        elif h.get("day_change") is not None:
            holdings_day_pnl += to_float(h.get("day_change")) * qty

    net_realised = sum(to_float(p.get("realised")) for p in net)
    net_unrealised = sum(to_float(p.get("unrealised")) for p in net)
    net_total_pnl = sum(to_float(p.get("pnl")) for p in net)
    day_positions_pnl = sum(to_float(p.get("pnl")) for p in day)

    combined_overall = holdings_pnl + net_total_pnl
    holdings_pnl_pct = (holdings_pnl / holdings_invested * 100) if holdings_invested > 0 else 0.0

    if console.width < 76:
        table = Table(title="IPOQuant | P&L Summary (Gross)", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("Category", style="cyan")
        table.add_column("Amount", justify="right", no_wrap=True)

        table.add_row("Holdings Invested", fmt_inr(holdings_invested))
        table.add_row("Holdings Current", fmt_inr(holdings_current))
        table.add_row("Holdings Overall P&L", f"{fmt_pnl(holdings_pnl)}\n{fmt_pct(holdings_pnl_pct)}")
        table.add_row("Holdings Day P&L", fmt_pnl(holdings_day_pnl))
        table.add_section()
        table.add_row("Positions Realised", fmt_pnl(net_realised))
        table.add_row("Positions Unrealised", fmt_pnl(net_unrealised))
        table.add_row("Net Positions P&L", fmt_pnl(net_total_pnl))
        table.add_row("Day Positions P&L", fmt_pnl(day_positions_pnl))
        table.add_section()
        table.add_row("[bold]Combined P&L[/bold]", fmt_pnl(combined_overall))
        console.print(table)
        console.print("  [dim]Holdings + Net Positions (excl. charges)[/dim]")
        return

    table = Table(title="IPOQuant | Profit & Loss Summary (Gross)", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Category", style="cyan")
    table.add_column("Amount", justify="right", no_wrap=True)
    table.add_column("Notes", style="dim")

    table.add_row("Holdings Invested", fmt_inr(holdings_invested), f"{len(holdings)} scrip(s)")
    table.add_row("Holdings Current", fmt_inr(holdings_current), "")
    table.add_row("Holdings Overall P&L", fmt_pnl(holdings_pnl), fmt_pct(holdings_pnl_pct))
    table.add_row("Holdings Day P&L", fmt_pnl(holdings_day_pnl), "vs previous close")
    table.add_section()
    table.add_row("Positions Realised", fmt_pnl(net_realised), f"{len(net)} net position(s)")
    table.add_row("Positions Unrealised", fmt_pnl(net_unrealised), "")
    table.add_row("Net Positions P&L", fmt_pnl(net_total_pnl), "realised + unrealised")
    table.add_row("Day Positions P&L", fmt_pnl(day_positions_pnl), f"{len(day)} day position(s)")
    table.add_section()
    table.add_row("[bold]Combined P&L[/bold]", fmt_pnl(combined_overall), "Holdings + Net Positions (excl. charges)")
    console.print(table)


def cmd_quote(session, args: list[str]) -> None:
    if not args:
        console.print("[yellow]Usage:[/yellow] quote <SYMBOL> [EXCHANGE:SYMBOL ...]  [dim](e.g. quote CARLINDIA)[/dim]")
        return

    instruments = [normalize_symbol(tok) for tok in args[:10]]
    quotes, source = fetch_quotes_with_fallback(session, instruments)

    if not quotes:
        console.print(
            "[yellow]Live quotes unavailable.[/yellow]\n"
            "[dim]Check symbol name or sign in to the free official Kite CLI (`kite-tui`).[/dim]"
        )
        return

    for key, q in quotes.items():
        ohlc = q.get("ohlc") or {}
        ltp = to_float(q.get("last_price"))
        prev_close = to_float(ohlc.get("close"))
        change = ltp - prev_close if prev_close > 0 else to_float(q.get("net_change"))
        chg_pct = (change / prev_close * 100) if prev_close > 0 else 0.0
        render_compact_card(
            key,
            [
                ("LTP", f"[bold]{fmt_inr(ltp)}[/bold]"),
                ("Change", f"{fmt_pnl(change)} ({fmt_pct(chg_pct)})"),
                ("Open / Close", f"{fmt_inr(ohlc.get('open'))} / {fmt_inr(prev_close)}"),
                ("Day High / Low", f"{fmt_inr(ohlc.get('high'))} / {fmt_inr(ohlc.get('low'))}"),
                ("Volume", f"{to_int(q.get('volume')):,}"),
                ("Circuit L / U", f"{fmt_inr(q.get('lower_circuit_limit'))} / {fmt_inr(q.get('upper_circuit_limit'))}"),
            ],
        )
    if source == "kite-cli":
        console.print("  [dim]Source: official Kite CLI (free fallback)[/dim]")


def cmd_watch(session, args: list[str]) -> None:
    items = _load_watchlist()
    action = args[0].lower() if args else "list"

    if action == "add":
        if len(args) < 2:
            console.print("[yellow]Usage:[/yellow] watch add <SYMBOL> [SYMBOL ...]")
            return
        added = []
        for raw in args[1:]:
            sym = normalize_symbol(raw)
            if sym not in items:
                items.append(sym)
                added.append(sym)
        _save_watchlist(items)
        console.print(f"[green]Added:[/green] {', '.join(added)}" if added else "[dim]Already on watchlist.[/dim]")
        return

    if action in {"rm", "remove", "del"}:
        if len(args) < 2:
            console.print("[yellow]Usage:[/yellow] watch rm <SYMBOL>")
            return
        sym = normalize_symbol(args[1])
        if sym in items:
            items.remove(sym)
            _save_watchlist(items)
            console.print(f"[yellow]Removed:[/yellow] {sym}")
        else:
            console.print(f"[dim]{sym} is not in your watchlist.[/dim]")
        return

    if action == "clear":
        _save_watchlist([])
        console.print("[yellow]Watchlist cleared.[/yellow]")
        return

    if not items:
        console.print("[dim]Watchlist is empty. Add symbols with: watch add CARLINDIA[/dim]")
        return

    quotes, source = fetch_quotes_with_fallback(session, items)
    if not quotes:
        console.print("[bold cyan]IPOQuant | Watchlist[/bold cyan] [dim](sign in for live quotes)[/dim]")
        for sym in items:
            console.print(f"  • {sym}")
        return

    table = Table(title="IPOQuant | Watchlist", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Symbol", style="cyan", no_wrap=True)
    table.add_column("LTP", justify="right", no_wrap=True)
    table.add_column("Change", justify="right", no_wrap=True)
    table.add_column("Chg %", justify="right", no_wrap=True)

    for sym in items:
        q = quotes.get(sym) or {}
        ohlc = q.get("ohlc") or {}
        ltp = to_float(q.get("last_price"))
        prev = to_float(ohlc.get("close"))
        chg = ltp - prev if prev > 0 else to_float(q.get("net_change"))
        pct = (chg / prev * 100) if prev > 0 else 0.0
        table.add_row(
            sym,
            fmt_inr(ltp) if ltp else "-",
            fmt_pnl(chg) if prev > 0 else "-",
            fmt_pct(pct) if prev > 0 else "-",
        )
    console.print(table)
    if source == "kite-cli":
        console.print("  [dim]Source: official Kite CLI (free fallback)[/dim]")


def cmd_export(kite, args: list[str]) -> None:
    if not args:
        console.print("[yellow]Usage:[/yellow] export <holdings|positions|orders|trades>")
        return

    target = args[0].lower()
    if target == "holdings":
        rows = kite.holdings()
    elif target == "positions":
        rows = kite.positions().get("net", [])
    elif target == "orders":
        rows = kite.orders()
    elif target == "trades":
        rows = kite.trades()
    else:
        console.print(
            f"[yellow]Unknown export target:[/yellow] {target}  [dim](holdings, positions, orders, trades)[/dim]"
        )
        return

    if not rows:
        console.print(f"[dim]No {target} rows to export.[/dim]")
        return

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = EXPORTS_DIR / f"{target}_{stamp}.csv"

    fieldnames = sorted({k for row in rows if isinstance(row, dict) for k in row.keys()})
    with out_path.open("w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        for row in rows:
            if isinstance(row, dict):
                writer.writerow(row)

    console.print(f"[green]Exported {len(rows)} row(s) to:[/green] {out_path}")


def calculate_delivery_net(buy_price: float, sell_price: float, qty: int, tax_mode: str = "stcg") -> dict:
    """Compute Zerodha equity delivery charges and estimated STCG/LTCG tax."""
    buy_val = buy_price * qty
    sell_val = sell_price * qty
    turnover = buy_val + sell_val

    brokerage = 0.0
    stt = round(buy_val * 0.001) + round(sell_val * 0.001)
    exch_txn = turnover * 0.0000297  # NSE equity delivery
    sebi = turnover * 0.000001       # Rs 10 / crore
    stamp_duty = round(buy_val * 0.00015)
    gst = 0.18 * (brokerage + exch_txn + sebi)
    dp_charge = 15.34                # CDSL + Zerodha DP charge incl. GST on sell

    total_charges = brokerage + stt + exch_txn + sebi + stamp_duty + gst + dp_charge
    gross_pnl = sell_val - buy_val
    net_before_tax = gross_pnl - total_charges

    mode = tax_mode.lower()
    if mode == "ltcg":
        taxable = max(0.0, net_before_tax - 125_000.0)
        est_tax = taxable * 0.125
        tax_label = "LTCG (12.5% above Rs.1.25L)"
    elif mode == "none":
        est_tax = 0.0
        tax_label = "None"
    else:
        mode = "stcg"
        est_tax = max(0.0, net_before_tax) * 0.20
        tax_label = "STCG (20%)"

    take_home = net_before_tax - est_tax
    breakeven = (buy_val + total_charges) / qty if qty > 0 else 0.0

    return {
        "buy_val": buy_val,
        "sell_val": sell_val,
        "gross_pnl": gross_pnl,
        "stt": stt,
        "exch_txn": exch_txn,
        "sebi": sebi,
        "stamp_duty": stamp_duty,
        "gst": gst,
        "dp_charge": dp_charge,
        "total_charges": total_charges,
        "net_before_tax": net_before_tax,
        "tax_mode": mode,
        "tax_label": tax_label,
        "est_tax": est_tax,
        "take_home": take_home,
        "breakeven": breakeven,
    }


def cmd_netpnl(session, args: list[str]) -> None:
    """Usage:
      netpnl <buy> <sell> <qty> [stcg|ltcg|none]
      netpnl <SYMBOL> [target_price] [stcg|ltcg|none]
    """
    if not args:
        console.print(
            "[yellow]Usage:[/yellow]\n"
            "  netpnl <buy> <sell> <qty> [stcg|ltcg|none]\n"
            "  netpnl <SYMBOL> [target_price] [stcg|ltcg|none]\n"
            "[dim]Example: netpnl CARLINDIA 550 stcg  |  netpnl 425 503.8 35[/dim]"
        )
        return

    first = args[0]
    tax_mode = "stcg"
    title = "Net P&L & Tax Estimator"

    try:
        buy_price = float(first)
        if len(args) < 3:
            console.print("[yellow]Usage:[/yellow] netpnl <buy> <sell> <qty> [stcg|ltcg|none]")
            return
        sell_price = float(args[1])
        qty = int(args[2])
        if len(args) >= 4:
            tax_mode = args[3].lower()
    except ValueError:
        if not session.is_authenticated:
            console.print("[yellow]Login required to look up holding symbol, or pass: netpnl <buy> <sell> <qty>[/yellow]")
            return
        sym = first.upper().split(":")[-1]
        holdings = session.kite.holdings()
        match = next((h for h in holdings if str(h.get("tradingsymbol", "")).upper() == sym), None)
        if not match:
            console.print(f"[dim]Holding '{sym}' not found. Try: netpnl <buy> <sell> <qty>[/dim]")
            return
        buy_price = to_float(match.get("average_price"))
        qty = to_int(match.get("quantity")) + to_int(match.get("t1_quantity"))
        sell_price = to_float(match.get("last_price"))
        if len(args) >= 2:
            if args[1].lower() in {"stcg", "ltcg", "none"}:
                tax_mode = args[1].lower()
            else:
                try:
                    sell_price = float(args[1])
                except ValueError:
                    console.print("[red]Invalid target price.[/red]")
                    return
        if len(args) >= 3:
            tax_mode = args[2].lower()
        title = f"Net P&L Estimator | {sym} ({qty} sh)"

    if buy_price <= 0 or sell_price <= 0 or qty <= 0:
        console.print("[red]Prices and quantity must be positive.[/red]")
        return

    res = calculate_delivery_net(buy_price, sell_price, qty, tax_mode)
    roi_pct = (res["take_home"] / res["buy_val"] * 100) if res["buy_val"] > 0 else 0.0

    render_compact_card(
        title,
        [
            ("Buy Value", f"{fmt_inr(res['buy_val'])} ({qty} @ {fmt_inr(buy_price)})"),
            ("Sell Value", f"{fmt_inr(res['sell_val'])} ({qty} @ {fmt_inr(sell_price)})"),
            ("Gross P&L", fmt_pnl(res["gross_pnl"])),
            ("STT (0.1% B+S)", fmt_inr(res["stt"])),
            ("Exch + SEBI + GST", fmt_inr(res["exch_txn"] + res["sebi"] + res["gst"])),
            ("Stamp Duty (0.015% B)", fmt_inr(res["stamp_duty"])),
            ("DP Charge (sell)", fmt_inr(res["dp_charge"])),
            ("Total Charges", fmt_inr(res["total_charges"])),
            ("Net Before Tax", fmt_pnl(res["net_before_tax"])),
            (res["tax_label"], fmt_inr(res["est_tax"])),
            ("Est. Take-Home P&L", f"[bold]{fmt_pnl(res['take_home'])}[/bold] ({fmt_pct(roi_pct)})"),
            ("Breakeven Price", fmt_inr(res["breakeven"])),
        ],
    )
    console.print("  [dim]Estimate only (excludes cess / other yearly gains & losses).[/dim]")
