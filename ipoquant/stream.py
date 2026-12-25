import json
import subprocess
import time
from datetime import datetime

from rich import box
from rich.console import Group
from rich.live import Live
from rich.table import Table

from .config import clean_kite_env, find_kite_cli
from .extras import send_webhook_notification, send_windows_toast
from .formatting import console, fmt_inr, fmt_pct, fmt_pnl, normalize_symbol, to_float, to_int
from .portfolio import _load_watchlist


def _resolve_tokens(exe: str, instruments: list[str]) -> tuple[dict[int, str], dict[str, dict]]:
    """Map instrument_token -> EXCHANGE:SYMBOL using a single `kite market ltp --json` call."""
    token_to_sym: dict[int, str] = {}
    initial_ltp: dict[str, dict] = {}
    try:
        proc = subprocess.run(
            [exe, "market", "ltp", *instruments, "--json"],
            env=clean_kite_env(),
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return token_to_sym, initial_ltp
        data = json.loads(proc.stdout)
        if isinstance(data, dict):
            for sym, payload in data.items():
                if isinstance(payload, dict) and payload.get("instrument_token") is not None:
                    token_to_sym[to_int(payload["instrument_token"])] = sym
                    initial_ltp[sym] = payload
    except Exception:
        pass
    return token_to_sym, initial_ltp


def _fetch_ws_ticks(exe: str, instruments: list[str], mode: str, timeout_s: int = 5) -> list[dict]:
    """Pull a WebSocket tick batch from official free `kite stream ticks --json`."""
    limit = max(1, len(instruments))
    try:
        proc = subprocess.run(
            [
                exe,
                "stream",
                "ticks",
                *instruments,
                "--mode",
                mode,
                "--limit",
                str(limit),
                "--timeout-seconds",
                str(timeout_s),
                "--json",
            ],
            env=clean_kite_env(),
            capture_output=True,
            text=True,
            timeout=timeout_s + 10,
            check=False,
        )
        if proc.returncode != 0 or not proc.stdout.strip():
            return []
        payload = json.loads(proc.stdout)
        if isinstance(payload, dict) and isinstance(payload.get("ticks"), list):
            return payload["ticks"]
    except Exception:
        pass
    return []


def tick_direction(prev_ltp: float | None, new_ltp: float) -> str:
    """Return Rich-formatted directional marker comparing consecutive ticks."""
    if prev_ltp is None or prev_ltp <= 0 or new_ltp <= 0:
        return "[dim]•[/dim]"
    if new_ltp > prev_ltp:
        return "[bold green]▲[/bold green]"
    if new_ltp < prev_ltp:
        return "[bold red]▼[/bold red]"
    return "[dim]•[/dim]"


def _build_renderable(
    instruments: list[str],
    state: dict[str, dict],
    prev_prices: dict[str, float],
    day_marks: dict[str, str],
    mode: str,
    above: float | None,
    below: float | None,
    cycle: int,
    last_updated: str,
    alerts: list[str],
    once: bool,
):
    parts = []
    compact = console.width < 95
    table = Table(
        title=f"IPOQuant | Live WebSocket ({mode.upper()})  •  tick #{cycle}  •  {last_updated}",
        title_style="bold cyan",
        box=box.ROUNDED,
    )
    table.add_column("Symbol", style="cyan", no_wrap=True)
    table.add_column("LTP", justify="right", no_wrap=True)
    if mode != "ltp":
        table.add_column("Change", justify="right", no_wrap=True)
        table.add_column("Chg %", justify="right", no_wrap=True)
        if not compact:
            table.add_column("Open", justify="right", no_wrap=True)
            table.add_column("High / Low", justify="right", no_wrap=True)
            table.add_column("Volume", justify="right", no_wrap=True)
    if above is not None or below is not None:
        table.add_column("Alert", no_wrap=True)

    for sym in instruments:
        tick = state.get(sym) or {}
        ltp = to_float(tick.get("last_price"))
        prev = to_float(tick.get("close"))
        chg = ltp - prev if prev > 0 else 0.0
        pct = (chg / prev * 100) if prev > 0 else 0.0
        arrow = tick_direction(prev_prices.get(sym), ltp)
        mark = day_marks.get(sym, "")

        alert_txt = "[dim]-[/dim]"
        if ltp > 0:
            if above is not None and ltp >= above:
                alert_txt = f"[bold green]>= {fmt_inr(above)}[/bold green]"
            elif below is not None and ltp <= below:
                alert_txt = f"[bold red]<= {fmt_inr(below)}[/bold red]"
            elif mark:
                alert_txt = mark

        row = [sym, f"{arrow} [bold]{fmt_inr(ltp)}[/bold]" if ltp > 0 else "[dim]-[/dim]"]
        if mode != "ltp":
            row.append(fmt_pnl(chg) if prev > 0 else "[dim]-[/dim]")
            row.append(fmt_pct(pct) if prev > 0 else "[dim]-[/dim]")
            if not compact:
                row.append(fmt_inr(tick.get("open")) if tick.get("open") else "[dim]-[/dim]")
                hi = tick.get("high")
                lo = tick.get("low")
                row.append(f"{fmt_inr(hi)} / {fmt_inr(lo)}" if (hi or lo) else "[dim]-[/dim]")
                row.append(f"{to_int(tick.get('volume')):,}")
        if above is not None or below is not None:
            row.append(alert_txt)
        table.add_row(*row)

    parts.append(table)

    # Full mode: render 5-level market depth for the first instrument with depth data
    if mode == "full":
        for sym in instruments:
            tick = state.get(sym) or {}
            depth = tick.get("depth")
            if isinstance(depth, dict):
                buys = depth.get("buy") or []
                sells = depth.get("sell") or []
                dt = Table(title=f"Market Depth | {sym}", title_style="bold cyan", box=box.ROUNDED)
                dt.add_column("Bid Qty", justify="right", style="green", no_wrap=True)
                dt.add_column("Bid", justify="right", style="green", no_wrap=True)
                dt.add_column("Ask", justify="right", style="red", no_wrap=True)
                dt.add_column("Ask Qty", justify="right", style="red", no_wrap=True)
                for i in range(max(len(buys), len(sells), 5)):
                    b = buys[i] if i < len(buys) else {}
                    s = sells[i] if i < len(sells) else {}
                    dt.add_row(
                        str(to_int(b.get("quantity"))),
                        fmt_inr(b.get("price")),
                        fmt_inr(s.get("price")),
                        str(to_int(s.get("quantity"))),
                    )
                parts.append(dt)
                break

    if alerts:
        for msg in alerts[-3:]:
            parts.append(f"  [bold yellow]ALERT:[/bold yellow] {msg}")

    if not once:
        parts.append("  [dim]Source: official Kite CLI WebSocket (free)  |  Press Ctrl+C to stop[/dim]")
    else:
        parts.append("  [dim]Source: official Kite CLI WebSocket (free snapshot)[/dim]")

    return Group(*parts)


def _parse_live_args(session, args: list[str]):
    raw_syms: list[str] = []
    mode = "quote"
    above: float | None = None
    below: float | None = None
    interval = 2.0
    once = False
    toast = False
    notify = False

    i = 0
    while i < len(args):
        tok = args[i]
        low = tok.lower()
        if low == "--mode" and i + 1 < len(args):
            mode = args[i + 1].lower()
            i += 2
        elif low == "--above" and i + 1 < len(args):
            above = float(args[i + 1])
            i += 2
        elif low == "--below" and i + 1 < len(args):
            below = float(args[i + 1])
            i += 2
        elif low == "--interval" and i + 1 < len(args):
            interval = max(0.5, float(args[i + 1]))
            i += 2
        elif low in {"--once", "-1"}:
            once = True
            i += 1
        elif low == "--toast":
            toast = True
            i += 1
        elif low == "--notify":
            notify = True
            i += 1
        else:
            raw_syms.append(tok)
            i += 1

    if mode not in {"ltp", "quote", "full"}:
        raise ValueError("Mode must be ltp, quote, or full.")

    if not raw_syms:
        return [], mode, above, below, interval, once, toast, notify

    if len(raw_syms) == 1 and raw_syms[0].lower() == "watch":
        instruments = _load_watchlist()
        if not instruments:
            raise LookupError("Watchlist is empty. Add symbols with: watch add CARLINDIA")
        return instruments, mode, above, below, interval, once, toast, notify

    if len(raw_syms) == 1 and raw_syms[0].lower() == "holdings":
        if not session.is_authenticated:
            raise LookupError("Login required for 'live holdings'.")
        holdings = session.kite.holdings()
        instruments = [
            f"{h.get('exchange', 'NSE')}:{h.get('tradingsymbol')}"
            for h in holdings
            if h.get("tradingsymbol")
        ]
        if not instruments:
            raise LookupError("No holdings found to stream.")
        return instruments[:20], mode, above, below, interval, once, toast, notify

    instruments = [normalize_symbol(s) for s in raw_syms[:20]]
    return instruments, mode, above, below, interval, once, toast, notify


def cmd_live(session, args: list[str]) -> None:
    if not args:
        console.print(
            "[yellow]Usage:[/yellow]\n"
            "  live <SYM ...> [--mode ltp|quote|full] [--above P] [--below P] [--interval S] [--once]\n"
            "  live holdings | live watch\n"
            "[dim]Example: live CARLINDIA --mode full --once[/dim]"
        )
        return

    exe = find_kite_cli()
    if not exe:
        console.print("[red]Official Kite CLI (`kite.exe`) not found.[/red]")
        return

    try:
        instruments, mode, above, below, interval, once, toast, notify = _parse_live_args(session, args)
    except ValueError as err:
        console.print(f"[red]Invalid arguments: {err}[/red]")
        return
    except LookupError as err:
        console.print(f"[yellow]{err}[/yellow]")
        return

    token_to_sym, initial = _resolve_tokens(exe, instruments)
    if not token_to_sym:
        console.print(
            "[yellow]Could not resolve instruments via official Kite CLI.[/yellow]\n"
            "[dim]Make sure you are signed in to Kite CLI (`kite-tui`) and symbols are valid.[/dim]"
        )
        return

    # Keep only instruments that resolved cleanly
    resolved_syms = [s for s in instruments if s in initial]
    if not resolved_syms:
        resolved_syms = list(initial.keys())

    state: dict[str, dict] = {sym: {"last_price": initial[sym].get("last_price")} for sym in resolved_syms}
    prev_prices: dict[str, float] = {}
    day_marks: dict[str, str] = {}
    triggered: set[str] = set()
    alerts: list[str] = []
    cycle = 0

    def _update_cycle() -> bool:
        nonlocal cycle
        ticks = _fetch_ws_ticks(exe, resolved_syms, mode=mode, timeout_s=5)
        if not ticks:
            return False
        cycle += 1
        for tick in ticks:
            tok = to_int(tick.get("instrument_token"))
            sym = token_to_sym.get(tok)
            if not sym:
                continue
            old_tick = state.get(sym) or {}
            old_ltp = to_float(old_tick.get("last_price"))
            if old_ltp > 0:
                prev_prices[sym] = old_ltp
            old_hi = to_float(old_tick.get("high"))
            old_lo = to_float(old_tick.get("low"))
            new_hi = to_float(tick.get("high"))
            new_lo = to_float(tick.get("low"))
            if old_hi > 0 and new_hi > old_hi:
                day_marks[sym] = "[bold green]NEW HIGH[/bold green]"
            elif old_lo > 0 and 0 < new_lo < old_lo:
                day_marks[sym] = "[bold red]NEW LOW[/bold red]"
            state[sym] = tick
            ltp = to_float(tick.get("last_price"))
            if above is not None and ltp >= above and f"{sym}:above" not in triggered:
                triggered.add(f"{sym}:above")
                msg = f"{sym} hit {fmt_inr(ltp)} (>= {fmt_inr(above)})"
                alerts.append(msg)
                console.bell()
                if toast:
                    send_windows_toast("IPOQuant Price Alert", msg)
                if notify:
                    send_webhook_notification("IPOQuant Price Alert", msg)
            if below is not None and ltp > 0 and ltp <= below and f"{sym}:below" not in triggered:
                triggered.add(f"{sym}:below")
                msg = f"{sym} dropped to {fmt_inr(ltp)} (<= {fmt_inr(below)})"
                alerts.append(msg)
                console.bell()
                if toast:
                    send_windows_toast("IPOQuant Price Alert", msg)
                if notify:
                    send_webhook_notification("IPOQuant Price Alert", msg)
        return True

    if once:
        if not _update_cycle():
            console.print("[yellow]No ticks received within timeout.[/yellow]")
            return
        stamp = datetime.now().strftime("%H:%M:%S")
        console.print(
            _build_renderable(resolved_syms, state, prev_prices, day_marks, mode, above, below, cycle, stamp, alerts, once=True)
        )
        return

    try:
        with Live(
            _build_renderable(resolved_syms, state, prev_prices, day_marks, mode, above, below, cycle, "connecting...", alerts, once=False),
            console=console,
            refresh_per_second=2,
            transient=False,
        ) as live:
            while True:
                _update_cycle()
                stamp = datetime.now().strftime("%H:%M:%S")
                live.update(
                    _build_renderable(resolved_syms, state, prev_prices, day_marks, mode, above, below, cycle, stamp, alerts, once=False)
                )
                time.sleep(interval)
    except KeyboardInterrupt:
        console.print("\n[dim]Stopped live stream.[/dim]")
