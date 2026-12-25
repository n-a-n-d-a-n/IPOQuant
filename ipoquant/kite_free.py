import json
import subprocess
from datetime import datetime, timedelta

from rich import box
from rich.table import Table

from .config import clean_kite_env, find_kite_cli
from .formatting import (
    console,
    fmt_inr,
    fmt_pct,
    fmt_pnl,
    fmt_status,
    normalize_symbol,
    render_compact_card,
    to_float,
    to_int,
)

SPARK_BLOCKS = "▁▂▃▄▅▆▇█"
DEFAULT_INDICES = ["NSE:NIFTY 50", "NSE:NIFTY BANK", "BSE:SENSEX", "NSE:INDIA VIX"]


def _run_kite_json(args: list[str], timeout: int = 20):
    exe = find_kite_cli()
    if not exe:
        console.print("[red]Official Kite CLI (`kite.exe`) not found.[/red]")
        return None
    try:
        proc = subprocess.run(
            [exe, *args, "--json"],
            env=clean_kite_env(),
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )
    except Exception as error:
        console.print(f"[red]Kite CLI call failed: {type(error).__name__}[/red]")
        return None

    if proc.returncode != 0:
        err = (proc.stderr or proc.stdout or "").strip()
        if "login" in err.lower() or "auth" in err.lower():
            console.print("[yellow]Official Kite CLI not logged in. Run `kite-tui` to sign in.[/yellow]")
        else:
            console.print(f"[red]Kite CLI error:[/red] {err[:200] or f'exit {proc.returncode}'}")
        return None

    text = proc.stdout.strip()
    if not text:
        return None
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        console.print("[red]Unexpected non-JSON response from Kite CLI.[/red]")
        return None


def _sparkline(values: list[float]) -> str:
    if not values:
        return ""
    lo, hi = min(values), max(values)
    if hi <= lo:
        return SPARK_BLOCKS[3] * len(values)
    span = hi - lo
    return "".join(SPARK_BLOCKS[min(len(SPARK_BLOCKS) - 1, int((v - lo) / span * (len(SPARK_BLOCKS) - 1)))] for v in values)


def _fmt_oi(val) -> str:
    n = to_float(val)
    if n >= 10_000_000:
        return f"{n / 10_000_000:.2f}Cr"
    if n >= 100_000:
        return f"{n / 100_000:.2f}L"
    if n >= 1_000:
        return f"{n / 1_000:.1f}k"
    return f"{int(n)}" if n else "-"


def cmd_indices() -> None:
    data = _run_kite_json(["market", "quote", *DEFAULT_INDICES])
    if not isinstance(data, dict) or not data:
        return

    table = Table(title="IPOQuant | Market Indices (Free Kite CLI)", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Index", style="cyan", no_wrap=True)
    table.add_column("Last", justify="right", no_wrap=True)
    table.add_column("Change", justify="right", no_wrap=True)
    table.add_column("Chg %", justify="right", no_wrap=True)
    if console.width >= 82:
        table.add_column("High / Low", justify="right", no_wrap=True)

    for sym in DEFAULT_INDICES:
        q = data.get(sym) or {}
        ohlc = q.get("ohlc") or {}
        ltp = to_float(q.get("last_price"))
        prev = to_float(ohlc.get("close"))
        chg = to_float(q.get("net_change")) if q.get("net_change") is not None else (ltp - prev)
        pct = (chg / prev * 100) if prev > 0 else 0.0
        name = sym.split(":", 1)[-1]
        row = [
            name,
            f"{ltp:,.2f}",
            f"[green]{chg:+,.2f}[/green]" if chg > 0 else (f"[red]{chg:+,.2f}[/red]" if chg < 0 else f"{chg:,.2f}"),
            fmt_pct(pct),
        ]
        if console.width >= 82:
            row.append(f"{to_float(ohlc.get('high')):,.2f} / {to_float(ohlc.get('low')):,.2f}")
        table.add_row(*row)
    console.print(table)


def cmd_search(args: list[str]) -> None:
    if not args:
        console.print("[yellow]Usage:[/yellow] search <QUERY> [--exchange NSE|BSE|NFO|MCX] [--limit N]")
        return

    query_parts = []
    extra = []
    i = 0
    while i < len(args):
        low = args[i].lower()
        if low in {"--exchange", "--limit"} and i + 1 < len(args):
            extra.extend([low, args[i + 1]])
            i += 2
        else:
            query_parts.append(args[i])
            i += 1

    query = " ".join(query_parts).strip()
    if not query:
        console.print("[yellow]Provide a search query (e.g. search RELIANCE or search NSE:infy).[/yellow]")
        return

    data = _run_kite_json(["market", "search", query, *extra])
    if not isinstance(data, dict):
        return

    matches = data.get("matches") or []
    if not matches:
        console.print(f"[dim]No instruments matched '{query}'.[/dim]")
        return

    table = Table(title=f"IPOQuant | Instrument Search ('{query}')", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Exch", style="dim", no_wrap=True)
    table.add_column("Symbol", style="cyan", no_wrap=True)
    table.add_column("Type", style="dim", no_wrap=True)
    table.add_column("Name")
    if console.width >= 88:
        table.add_column("Token", style="dim", justify="right", no_wrap=True)

    for m in matches[:20]:
        row = [
            str(m.get("exchange", "-")),
            str(m.get("tradingsymbol", "-")),
            str(m.get("instrument_type", "-")),
            str(m.get("name", "-"))[:34],
        ]
        if console.width >= 88:
            row.append(str(m.get("instrument_token", "-")))
        table.add_row(*row)
    console.print(table)


def cmd_candles(args: list[str]) -> None:
    """Usage: candles <SYM> [interval=day] [days=30]"""
    if not args:
        console.print(
            "[yellow]Usage:[/yellow] candles <SYMBOL> [interval=day] [days=30]\n"
            "[dim]Intervals: minute, 3minute, 5minute, 10minute, 15minute, 30minute, 60minute, day[/dim]"
        )
        return

    sym = normalize_symbol(args[0])
    interval = args[1].lower() if len(args) >= 2 else "day"
    try:
        days = int(args[2]) if len(args) >= 3 else 30
    except ValueError:
        console.print("[red]Invalid days count.[/red]")
        return
    days = max(1, min(days, 365))

    resolved = _run_kite_json(["market", "resolve", sym])
    if not isinstance(resolved, dict) or not (resolved.get("matches") or []):
        console.print(f"[dim]Could not resolve '{sym}'.[/dim]")
        return

    token = resolved["matches"][0].get("instrument_token")
    if not token:
        console.print(f"[dim]No instrument token found for '{sym}'.[/dim]")
        return

    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=days)
    data = _run_kite_json([
        "historical",
        "candles",
        "--instrument-token",
        str(token),
        "--interval",
        interval,
        "--from",
        start_dt.strftime("%Y-%m-%d 00:00:00"),
        "--to",
        end_dt.strftime("%Y-%m-%d 23:59:59"),
    ])
    if not isinstance(data, dict):
        return

    candles = data.get("candles") or []
    if not candles:
        console.print(f"[dim]No {interval} candles returned for {sym} in the last {days} day(s).[/dim]")
        return

    closes = [to_float(c[4]) for c in candles]
    highs = [to_float(c[2]) for c in candles]
    lows = [to_float(c[3]) for c in candles]
    first_open = to_float(candles[0][1])
    last_close = closes[-1]
    period_ret = ((last_close - first_open) / first_open * 100) if first_open > 0 else 0.0

    spark = _sparkline(closes[-32:])
    render_compact_card(
        f"{sym} ({interval}, {len(candles)} bar(s))",
        [
            ("Trend", f"[cyan]{spark}[/cyan]" if spark else "-"),
            ("Period Return", fmt_pct(period_ret)),
            ("Range High / Low", f"{fmt_inr(max(highs))} / {fmt_inr(min(lows))}"),
            ("Last Close", fmt_inr(last_close)),
        ],
    )

    shown = candles[-12:]
    table = Table(title=f"Recent {len(shown)} Candle(s) | {sym}", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Date/Time", style="dim", no_wrap=True)
    table.add_column("Open", justify="right", no_wrap=True)
    table.add_column("High", justify="right", no_wrap=True)
    table.add_column("Low", justify="right", no_wrap=True)
    table.add_column("Close", justify="right", no_wrap=True)
    if console.width >= 78:
        table.add_column("Volume", justify="right", no_wrap=True)

    for c in shown:
        ts = str(c[0])[:10] if interval == "day" else str(c[0])[:16].replace("T", " ")
        row = [ts, fmt_inr(c[1]), fmt_inr(c[2]), fmt_inr(c[3]), fmt_inr(c[4])]
        if console.width >= 78:
            row.append(f"{to_int(c[5]):,}")
        table.add_row(*row)
    console.print(table)


def _render_ascii_chart(candles: list, title: str, interval: str) -> None:
    """Render a responsive multi-row Unicode price chart with Y-axis prices and X-axis times."""
    closes = [to_float(c[4]) for c in candles]
    if not closes:
        return

    chart_w = max(24, min(console.width - 16, 72))
    chart_h = 12

    # Downsample/bucket closes to chart_w columns so the graph always fits cleanly
    if len(closes) > chart_w:
        sampled = []
        sampled_ts = []
        step = len(closes) / chart_w
        for i in range(chart_w):
            idx = min(len(closes) - 1, int(i * step))
            sampled.append(closes[idx])
            sampled_ts.append(candles[idx][0])
    else:
        sampled = closes
        sampled_ts = [c[0] for c in candles]

    lo = min(sampled)
    hi = max(sampled)
    pad = (hi - lo) * 0.05 if hi > lo else max(1.0, lo * 0.01)
    y_min = lo - pad
    y_max = hi + pad
    y_span = y_max - y_min

    first_open = to_float(candles[0][1])
    last_close = closes[-1]
    is_up = last_close >= first_open
    line_color = "green" if is_up else "red"

    grid = [[" " for _ in range(len(sampled))] for _ in range(chart_h)]
    prev_row = None
    for x, val in enumerate(sampled):
        r = int(round((y_max - val) / y_span * (chart_h - 1)))
        r = max(0, min(chart_h - 1, r))
        if prev_row is not None and abs(r - prev_row) > 1:
            r_lo, r_hi = (prev_row, r) if prev_row < r else (r, prev_row)
            for fill_r in range(r_lo + 1, r_hi):
                grid[fill_r][x] = "│"
        grid[r][x] = "●"
        prev_row = r

    ret_pct = ((last_close - first_open) / first_open * 100) if first_open > 0 else 0.0
    console.print(
        f"[bold cyan]{title}[/bold cyan]  "
        f"[dim]O:[/dim] {fmt_inr(first_open)}  "
        f"[dim]H:[/dim] {fmt_inr(max(to_float(c[2]) for c in candles))}  "
        f"[dim]L:[/dim] {fmt_inr(min(to_float(c[3]) for c in candles))}  "
        f"[dim]C:[/dim] {fmt_inr(last_close)} ({fmt_pct(ret_pct)})"
    )

    for r in range(chart_h):
        label_val = y_max - (r / (chart_h - 1)) * y_span
        y_label = f"{label_val:9,.2f}"
        body = "".join(grid[r])
        console.print(f"[dim]{y_label} ┤[/dim][{line_color}]{body}[/{line_color}]")

    axis = "─" * len(sampled)
    console.print(f"[dim]{' ' * 10}└{axis}[/dim]")

    fmt_ts = (lambda t: str(t)[:10]) if interval == "day" else (lambda t: str(t)[11:16])
    t_start = fmt_ts(sampled_ts[0])
    t_mid = fmt_ts(sampled_ts[len(sampled_ts) // 2])
    t_end = fmt_ts(sampled_ts[-1])
    gap1 = max(1, (len(sampled) - len(t_start) - len(t_mid) - len(t_end)) // 2)
    gap2 = max(1, len(sampled) - len(t_start) - len(t_mid) - len(t_end) - gap1)
    console.print(f"[dim]{' ' * 11}{t_start}{' ' * gap1}{t_mid}{' ' * gap2}{t_end}[/dim]")


def cmd_chart(args: list[str]) -> None:
    """Usage: chart <SYM> [interval=5minute] [days=2]"""
    if not args:
        console.print(
            "[yellow]Usage:[/yellow] chart <SYMBOL> [interval=5minute] [days=2]\n"
            "[dim]Example: chart CARLINDIA 5minute 2  |  chart INFY day 60[/dim]"
        )
        return

    sym = normalize_symbol(args[0])
    interval = args[1].lower() if len(args) >= 2 else "5minute"
    try:
        days = int(args[2]) if len(args) >= 3 else (2 if interval != "day" else 60)
    except ValueError:
        console.print("[red]Invalid days count.[/red]")
        return
    days = max(1, min(days, 365))

    resolved = _run_kite_json(["market", "resolve", sym])
    if not isinstance(resolved, dict) or not (resolved.get("matches") or []):
        console.print(f"[dim]Could not resolve '{sym}'.[/dim]")
        return

    token = resolved["matches"][0].get("instrument_token")
    if not token:
        console.print(f"[dim]No instrument token found for '{sym}'.[/dim]")
        return

    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=days)
    data = _run_kite_json([
        "historical",
        "candles",
        "--instrument-token",
        str(token),
        "--interval",
        interval,
        "--from",
        start_dt.strftime("%Y-%m-%d 00:00:00"),
        "--to",
        end_dt.strftime("%Y-%m-%d 23:59:59"),
    ])
    if not isinstance(data, dict):
        return

    candles = data.get("candles") or []
    if len(candles) < 2:
        console.print(
            f"[dim]Only {len(candles)} '{interval}' candle(s) found for {sym} in the last {days} day(s). "
            "Try a shorter interval like '5minute 2'.[/dim]"
        )
        return

    _render_ascii_chart(candles, f"{sym} ({interval}, {len(candles)} bars)", interval)


def cmd_options(args: list[str]) -> None:
    """Usage: options <UNDERLYING> [strikes=5] [--expiry YYYY-MM-DD]"""
    if not args:
        console.print("[yellow]Usage:[/yellow] options <UNDERLYING> [strikes=5] [--expiry YYYY-MM-DD]  [dim](e.g. options NIFTY 5)[/dim]")
        return

    underlying = args[0].upper()
    strikes = "5"
    expiry = None
    i = 1
    while i < len(args):
        tok = args[i]
        if tok.lower() == "--expiry" and i + 1 < len(args):
            expiry = args[i + 1]
            i += 2
        elif tok.isdigit():
            strikes = str(max(0, min(int(tok), 25)))
            i += 1
        else:
            i += 1

    cmd = ["options", "chain", underlying, "--strikes", strikes]
    if expiry:
        cmd.extend(["--expiry", expiry])
    data = _run_kite_json(cmd)
    if not isinstance(data, dict):
        return

    rows = data.get("rows") or []
    if not rows:
        console.print(f"[dim]No option chain data returned for {underlying}.[/dim]")
        return

    pcr = data.get("window_pcr")
    pcr_txt = f"{to_float(pcr):.2f}" if pcr is not None else "-"
    console.print(
        f"  [bold cyan]{data.get('underlying', underlying)}[/bold cyan]  "
        f"[dim]Expiry:[/dim] {data.get('expiry', '-')}  "
        f"[dim]Spot:[/dim] {to_float(data.get('spot')):,.2f}  "
        f"[dim]Window PCR:[/dim] {pcr_txt}"
    )

    table = Table(title="IPOQuant | Option Chain (Free Kite CLI)", title_style="bold cyan", box=box.ROUNDED)
    if console.width >= 76:
        table.add_column("Call OI", justify="right", style="green", no_wrap=True)
    table.add_column("Call LTP", justify="right", style="green", no_wrap=True)
    table.add_column("Strike", justify="center", style="bold", no_wrap=True)
    table.add_column("Put LTP", justify="right", style="red", no_wrap=True)
    if console.width >= 76:
        table.add_column("Put OI", justify="right", style="red", no_wrap=True)

    for r in rows:
        call = r.get("call") or {}
        put = r.get("put") or {}
        strike = f"{to_float(r.get('strike')):,.0f}"
        if r.get("atm"):
            strike = f"[bold yellow]*{strike}*[/bold yellow]"
        row = []
        if console.width >= 76:
            row.append(_fmt_oi(call.get("oi")))
        row.extend([
            fmt_inr(call.get("last_price")) if call.get("last_price") is not None else "-",
            strike,
            fmt_inr(put.get("last_price")) if put.get("last_price") is not None else "-",
        ])
        if console.width >= 76:
            row.append(_fmt_oi(put.get("oi")))
        table.add_row(*row)
    console.print(table)


def cmd_gtt() -> None:
    data = _run_kite_json(["gtt", "list"])
    if data is None:
        return
    items = data if isinstance(data, list) else (data.get("data") or [])
    if not items:
        console.print("[dim]No GTT triggers found.[/dim]")
        return

    table = Table(title="IPOQuant | GTT Triggers", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("ID", style="dim", no_wrap=True)
    table.add_column("Symbol", style="cyan", no_wrap=True)
    table.add_column("Type", style="dim", no_wrap=True)
    table.add_column("Triggers", justify="right", no_wrap=True)
    table.add_column("Status", no_wrap=True)

    for g in items:
        cond = g.get("condition") or {}
        triggers = ", ".join(fmt_inr(t) for t in (cond.get("trigger_values") or []))
        table.add_row(
            str(g.get("id", "-")),
            str(cond.get("tradingsymbol", "-")),
            str(g.get("type", "-")),
            triggers or "-",
            fmt_status(g.get("status")),
        )
    console.print(table)


def cmd_alerts() -> None:
    data = _run_kite_json(["alerts", "list"])
    if data is None:
        return
    items = data if isinstance(data, list) else (data.get("data") or [])
    if not items:
        console.print("[dim]No server-side price alerts found.[/dim]")
        return

    table = Table(title="IPOQuant | Price Alerts", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Name", style="cyan")
    table.add_column("Rule")
    table.add_column("Status", no_wrap=True)

    for a in items:
        lhs = f"{a.get('lhs_exchange', '')}:{a.get('lhs_tradingsymbol', '')}".strip(":")
        op = a.get("operator", "")
        rhs = a.get("rhs_constant")
        if rhs is None:
            rhs = f"{a.get('rhs_exchange', '')}:{a.get('rhs_tradingsymbol', '')}".strip(":")
        table.add_row(str(a.get("name", "-")), f"{lhs} {op} {rhs}", fmt_status(a.get("status")))
    console.print(table)


def cmd_auctions() -> None:
    data = _run_kite_json(["portfolio", "auctions"])
    if data is None:
        return
    items = data if isinstance(data, list) else (data.get("data") or [])
    if not items:
        console.print("[dim]No holdings available in current auctions.[/dim]")
        return

    table = Table(title="IPOQuant | Auctions", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Symbol", style="cyan", no_wrap=True)
    table.add_column("Qty", justify="right", no_wrap=True)
    table.add_column("Last Price", justify="right", no_wrap=True)
    for a in items:
        table.add_row(
            str(a.get("tradingsymbol", "-")),
            str(to_int(a.get("quantity"))),
            fmt_inr(a.get("last_price")),
        )
    console.print(table)


def cmd_mf(args: list[str]) -> None:
    """Usage: mf [holdings|sips|orders|search <query>]"""
    sub = args[0].lower() if args else "holdings"

    if sub == "search":
        q = " ".join(args[1:]).strip()
        if not q:
            console.print("[yellow]Usage:[/yellow] mf search <fund name or ISIN>")
            return
        data = _run_kite_json(["mf", "search", q])
        if not data:
            return
        items = data if isinstance(data, list) else (data.get("matches") or data.get("data") or [])
        if not items:
            console.print(f"[dim]No mutual funds matched '{q}'.[/dim]")
            return
        table = Table(title=f"IPOQuant | MF Search ('{q}')", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("ISIN / Symbol", style="cyan", no_wrap=True)
        table.add_column("Fund Name")
        table.add_column("Plan", style="dim", no_wrap=True)
        for m in items[:15]:
            table.add_row(
                str(m.get("tradingsymbol") or m.get("isin") or "-"),
                str(m.get("name", "-"))[:44],
                str(m.get("plan", "-")),
            )
        console.print(table)
        return

    if sub == "sips":
        data = _run_kite_json(["mf", "sips"])
        if data is None:
            return
        items = data if isinstance(data, list) else (data.get("data") or [])
        if not items:
            console.print("[dim]No active or paused SIPs found.[/dim]")
            return
        table = Table(title="IPOQuant | Mutual Fund SIPs", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("Fund", style="cyan")
        table.add_column("Amount", justify="right", no_wrap=True)
        table.add_column("Freq", style="dim", no_wrap=True)
        table.add_column("Status", no_wrap=True)
        for s in items:
            table.add_row(
                str(s.get("fund") or s.get("tradingsymbol") or "-"),
                fmt_inr(s.get("instalment_amount")),
                str(s.get("frequency", "-")),
                fmt_status(s.get("status")),
            )
        console.print(table)
        return

    if sub == "orders":
        data = _run_kite_json(["mf", "orders"])
        if data is None:
            return
        items = data if isinstance(data, list) else (data.get("data") or [])
        if not items:
            console.print("[dim]No mutual fund orders in the last 7 days.[/dim]")
            return
        table = Table(title="IPOQuant | MF Orders (7d)", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("Fund", style="cyan")
        table.add_column("Type", style="dim", no_wrap=True)
        table.add_column("Amount", justify="right", no_wrap=True)
        table.add_column("Status", no_wrap=True)
        for o in items:
            table.add_row(
                str(o.get("fund") or o.get("tradingsymbol") or "-"),
                str(o.get("transaction_type", "-")),
                fmt_inr(o.get("amount")),
                fmt_status(o.get("status")),
            )
        console.print(table)
        return

    # Default: holdings
    data = _run_kite_json(["mf", "holdings"])
    if data is None:
        return
    items = data if isinstance(data, list) else (data.get("data") or [])
    if not items:
        console.print("[dim]No mutual fund holdings found.[/dim]")
        return

    table = Table(title="IPOQuant | Mutual Fund Holdings", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Fund", style="cyan")
    table.add_column("Units", justify="right", no_wrap=True)
    table.add_column("Avg NAV", justify="right", no_wrap=True)
    table.add_column("Last NAV", justify="right", no_wrap=True)
    table.add_column("P&L", justify="right", no_wrap=True)
    for h in items:
        qty = to_float(h.get("quantity"))
        avg = to_float(h.get("average_price"))
        nav = to_float(h.get("last_price"))
        pnl = (nav - avg) * qty
        table.add_row(
            str(h.get("fund") or h.get("tradingsymbol") or "-"),
            f"{qty:.3f}",
            fmt_inr(avg),
            fmt_inr(nav),
            fmt_pnl(pnl),
        )
    console.print(table)


def cmd_preview_margin(args: list[str]) -> None:
    """Strictly read-only margin & charge preview via `kite margins orders --file`.

    Usage: preview-margin <BUY|SELL> <SYM> <QTY> [LIMIT_PRICE] [CNC|MIS|NRML]
    """
    import os
    import tempfile

    if len(args) < 3:
        console.print(
            "[yellow]Usage:[/yellow] preview-margin <BUY|SELL> <SYMBOL> <QTY> [PRICE] [CNC|MIS|NRML]\n"
            "[dim]Example: preview-margin BUY CARLINDIA 10 500 CNC  (dry-run only, never places an order)[/dim]"
        )
        return

    side = args[0].upper()
    if side not in {"BUY", "SELL"}:
        console.print("[red]Side must be BUY or SELL.[/red]")
        return

    sym_full = normalize_symbol(args[1])
    exch, tradingsym = sym_full.split(":", 1)
    try:
        qty = int(args[2])
        price = float(args[3]) if len(args) >= 4 else 0.0
    except ValueError:
        console.print("[red]Quantity must be an integer and price must be numeric.[/red]")
        return
    if qty <= 0 or price < 0:
        console.print("[red]Quantity must be positive and price cannot be negative.[/red]")
        return

    product = args[4].upper() if len(args) >= 5 else "CNC"
    order_type = "LIMIT" if price > 0 else "MARKET"

    payload = [{
        "exchange": exch,
        "tradingsymbol": tradingsym,
        "transaction_type": side,
        "variety": "regular",
        "product": product,
        "order_type": order_type,
        "quantity": qty,
        "price": price,
    }]

    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as tf:
            json.dump(payload, tf)
            tmp_path = tf.name
        data = _run_kite_json(["margins", "orders", "--file", tmp_path])
    finally:
        if tmp_path and os.path.exists(tmp_path):
            os.unlink(tmp_path)

    if not isinstance(data, list) or not data:
        return

    item = data[0]
    charges = item.get("charges") or {}
    gst = charges.get("gst") or {}
    total_charges = to_float(charges.get("total"))
    req_margin = to_float(item.get("total"))

    render_compact_card(
        f"Margin Preview (DRY RUN) | {side} {qty} {sym_full}",
        [
            ("Product / Type", f"{product} / {order_type}"),
            ("Price", fmt_inr(price) if price > 0 else "MARKET"),
            ("Required Margin", f"[bold]{fmt_inr(req_margin)}[/bold]"),
            ("Leverage", f"{to_float(item.get('leverage')):.1f}x"),
            ("Brokerage", fmt_inr(charges.get("brokerage"))),
            ("STT / Txn Tax", fmt_inr(charges.get("transaction_tax"))),
            ("Exch + SEBI + GST", fmt_inr(
                to_float(charges.get("exchange_turnover_charge"))
                + to_float(charges.get("sebi_turnover_charge"))
                + to_float(gst.get("total"))
            )),
            ("Stamp Duty", fmt_inr(charges.get("stamp_duty"))),
            ("Est. Order Charges", f"[bold]{fmt_inr(total_charges)}[/bold]"),
        ],
    )
    console.print("  [dim]Preview only — no order was placed (READ ONLY).[/dim]")
