import shlex
import subprocess
import sys

from kiteconnect.exceptions import TokenException
from rich import box
from rich.panel import Panel
from rich.table import Table

from . import __version__
from .analytics import cmd_ta, cmd_tradebook
from .auth import KiteSession
from .cache import clear_cache
from .config import CACHE_DIR, ENV_FILE, HISTORY_FILE, TOKEN_FILE, clean_kite_env, find_kite_cli
from .extras import cmd_notify, cmd_registrar, cmd_report
from .formatting import console
from .intraday import cmd_ijournal, cmd_levels, cmd_mis_pnl, cmd_plan, cmd_risk, cmd_scan
from .ipo import (
    cmd_allot,
    cmd_calc,
    cmd_ipo_accuracy,
    cmd_ipo_backtest,
    cmd_ipo_cal,
    cmd_ipo_perf,
    cmd_ipo_score,
    cmd_ipos,
    cmd_portfolio_ipo,
)
from .journal import cmd_journal
from .kite_free import (
    cmd_alerts,
    cmd_auctions,
    cmd_candles,
    cmd_chart,
    cmd_gtt,
    cmd_indices,
    cmd_mf,
    cmd_options,
    cmd_preview_margin,
    cmd_search,
)
from .portfolio import (
    cmd_dashboard,
    cmd_export,
    cmd_funds,
    cmd_holdings,
    cmd_netpnl,
    cmd_order_history,
    cmd_orders,
    cmd_pnl,
    cmd_positions,
    cmd_quote,
    cmd_trades,
    cmd_watch,
)
from .stream import cmd_live
from .telegram_bot import cmd_bot, cmd_bot_chatid
from .trade import cmd_alert_add, cmd_alert_rm, cmd_cancel, cmd_gtt_add, cmd_gtt_rm, cmd_modify, cmd_trade
from .web import cmd_web

ALL_COMMAND_NAMES = [
    "dashboard",
    "holdings",
    "funds",
    "balance",
    "cash",
    "positions",
    "orders",
    "order-history",
    "trades",
    "pnl",
    "netpnl",
    "quote",
    "live",
    "indices",
    "search",
    "candles",
    "chart",
    "graph",
    "ta",
    "tradebook",
    "options",
    "preview-margin",
    "buy",
    "sell",
    "modify",
    "cancel",
    "gtt",
    "gtt-add",
    "gtt-rm",
    "alerts",
    "alert-add",
    "alert-rm",
    "mf",
    "auctions",
    "registrar",
    "report",
    "web",
    "notify",
    "bot",
    "bot-chatid",
    "levels",
    "risk",
    "mis-pnl",
    "scan",
    "plan",
    "ijournal",
    "watch",
    "export",
    "ipos",
    "ipo-score",
    "ipo-perf",
    "ipo-accuracy",
    "ipo-backtest",
    "ipo-cal",
    "portfolio-ipo",
    "calc",
    "allot",
    "journal",
    "kite-tui",
    "doctor",
    "cache-clear",
    "login",
    "logout",
    "clear",
    "help",
    "exit",
    "quit",
]


def _make_prompt_reader():
    """Create a prompt_toolkit session with Tab autocomplete & history, or fallback to rich input."""
    if not sys.stdin.isatty():
        return lambda: console.input("\n[bold cyan]IPOQuant > [/bold cyan]")

    try:
        from prompt_toolkit import PromptSession
        from prompt_toolkit.auto_suggest import AutoSuggestFromHistory
        from prompt_toolkit.completion import WordCompleter
        from prompt_toolkit.formatted_text import ANSI
        from prompt_toolkit.history import FileHistory

        completer = WordCompleter(ALL_COMMAND_NAMES, ignore_case=True, sentence=True)
        pt_session = PromptSession(
            history=FileHistory(str(HISTORY_FILE)),
            auto_suggest=AutoSuggestFromHistory(),
            completer=completer,
            complete_while_typing=False,
        )
        prompt_text = ANSI("\n\x1b[1;36mIPOQuant > \x1b[0m")
        return lambda: pt_session.prompt(prompt_text)
    except Exception:
        return lambda: console.input("\n[bold cyan]IPOQuant > [/bold cyan]")


def cmd_kite_tui() -> None:
    exe = find_kite_cli()
    if not exe:
        console.print("[red]Official Kite CLI (`kite.exe`) not found.[/red]")
        return

    console.print("[cyan]Launching Zerodha Kite CLI...[/cyan] [dim](Press '6' inside TUI for IPO & Bids)[/dim]")
    try:
        subprocess.run([exe], env=clean_kite_env(), check=False)
    except KeyboardInterrupt:
        pass
    console.print("[dim]Returned to IPOQuant.[/dim]")


def cmd_doctor(session: KiteSession) -> None:
    from .formatting import render_compact_card

    exe = find_kite_cli()
    kite_cli_status = "[red]not found[/red]"
    if exe:
        try:
            proc = subprocess.run(
                [exe, "doctor"],
                env=clean_kite_env(),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            kite_cli_status = "[green]connected[/green]" if proc.returncode == 0 else "[yellow]installed (login needed)[/yellow]"
        except Exception:
            kite_cli_status = "[yellow]installed (check failed)[/yellow]"

    cache_files = list(CACHE_DIR.glob("*.json")) if CACHE_DIR.exists() else []
    render_compact_card(
        f"IPOQuant v{__version__} | System Check",
        [
            (".env Credentials", "[green]found[/green]" if ENV_FILE.exists() else "[red]missing[/red]"),
            ("Saved Token File", "[green]present[/green]" if TOKEN_FILE.exists() else "[dim]none[/dim]"),
            ("Kite Connect Session", "[green]authenticated[/green]" if session.is_authenticated else "[yellow]logged out[/yellow]"),
            ("Official kite.exe", kite_cli_status),
            ("Cached IPO Feeds", f"{len(cache_files)} file(s)"),
        ],
    )


def cmd_help() -> None:
    sections = [
        ("Portfolio (Zerodha)", [
            ("dashboard", "Account summary, holdings value, positions, orders & cash"),
            ("holdings", "Long-term equity holdings with P&L and day change"),
            ("funds", "Available margins, cash & utilised debits (alias: balance, cash)"),
            ("positions", "Open net and intraday positions"),
            ("orders", "Today's order book"),
            ("order-history <ID>", "Lifecycle/rejection reason for one order ID"),
            ("trades", "Today's executed trades and turnover"),
            ("pnl", "Gross P&L breakdown across holdings and positions"),
            ("netpnl <arg>", "Delivery charges + STCG/LTCG tax (netpnl CARLINDIA 550)"),
            ("tradebook <csv>", "Analyze Zerodha Console tradebook CSV (FIFO STCG/LTCG)"),
            ("export <tbl>", "Export holdings, positions, orders, or trades to CSV"),
            ("report \\[--open]", "Generate dark-mode HTML dashboard with SVG charts"),
            ("web \\[port]", "Start live local web dashboard on 127.0.0.1:8080"),
        ]),
        ("Market & Watchlist (Free kite CLI)", [
            ("indices", "NIFTY 50, NIFTY BANK, SENSEX & INDIA VIX snapshot"),
            ("quote <SYM>", "Live quote snapshot (e.g. quote CARLINDIA, BSE:TCS)"),
            ("live <SYM>", "Free WebSocket ticker (--mode full, --above/--below, --toast)"),
            ("search <q>", "Search NSE/BSE/NFO/MCX instrument master"),
            ("candles <SYM>", "Historical OHLCV + sparkline (candles CARLINDIA day 30)"),
            ("chart <SYM>", "Terminal price graph (chart CARLINDIA 5minute 2)"),
            ("ta <SYM>", "SMA/EMA, RSI(14), MACD, Bollinger, ATR & VWAP"),
            ("options <SYM>", "Option chain & PCR (e.g. options NIFTY 5)"),
            ("preview-margin", "Dry-run margin & charge preview (never places orders)"),
            ("watch \\[cmd]", "Watchlist: list, add <SYM>, rm <SYM>, clear"),
        ]),
        ("More Free Kite Account Data (Read-Only)", [
            ("mf \\[sub]", "Mutual funds: holdings, sips, orders, search <q>"),
            ("gtt", "List server-side GTT triggers"),
            ("alerts", "List server-side price alerts"),
            ("auctions", "Holdings available in current auctions"),
        ]),
        ("Intraday Trading (v3.0)", [
            ("levels <SYM>", "PDH/PDL, Classic & Camarilla Pivots, ORB 15m/30m"),
            ("risk <c> <%> ...", "Position sizer & R:R (risk 50000 1 1500 1485 1530)"),
            ("mis-pnl <b> <s> <q>", "Zerodha intraday MIS charges & breakeven"),
            ("scan \\[nifty|watch]", "Multi-stock mover, gap % & day-range scanner"),
            ("plan <SYM> ...", "Unified checklist: levels + risk + MIS margin"),
            ("ijournal \\[cmd]", "Setup journal: list, add, close, summary, rm"),
        ]),
        ("IPO Research & Tools (No login needed)", [
            ("ipos \\[-r]", "Upcoming & open Indian IPOs with GMP (-r forces refresh)"),
            ("ipo-score \\[-r]", "Heuristic 0-100 conviction/risk score for upcoming IPOs"),
            ("ipo-perf \\[q]", "Listed IPO performance vs issue price (symbol or count)"),
            ("ipo-accuracy \\[q]", "GMP vs actual NSE listing accuracy audit"),
            ("ipo-backtest", "Mainboard vs SME & GMP bucket historical backtest"),
            ("ipo-cal \\[ics]", "IPO open/close countdowns (add 'ics' to export .ics)"),
            ("portfolio-ipo", "Match your Zerodha holdings to IPO listing & GMP data"),
            ("calc <p> <lot>", "IPO cost, category & est. profit (calc 265 56 1 14)"),
            ("allot <x> \\[n]", "Allotment odds across n PANs (allot 12.5 3 14840)"),
            ("registrar \\[q]", "Official IPO allotment check portals (MUFG/KFin/BSE/NSE)"),
            ("journal \\[cmd]", "Application log: list, add, status, summary, rm"),
        ]),
        ("Order Execution (DRY-RUN by default, free kite CLI)", [
            ("buy <SYM> <QTY>", "Buy order (add --live & type CONFIRM to execute)"),
            ("sell <SYM> <QTY>", "Sell order (add --live & type CONFIRM to execute)"),
            ("modify <ID>", "Modify open order (--price P, --qty Q, --live)"),
            ("cancel <ID>", "Cancel open order (add --live & type CONFIRM)"),
            ("gtt-add / gtt-rm", "Create/delete GTT trigger (dry-run by default)"),
            ("alert-add / rm", "Create/delete price alert (dry-run by default)"),
            ("notify <msg>", "Send Telegram/Discord webhook alert (via .env)"),
            ("bot", "Run interactive READ-ONLY Telegram bot (chat_id locked)"),
            ("bot-chatid", "Find your Telegram chat ID for .env setup"),
        ]),
        ("Session & Utilities", [
            ("kite-tui", "Launch official Kite CLI TUI (press 6 for IPO & Bids)"),
            ("doctor", "Verify .env, sessions, official kite.exe & cache"),
            ("cache-clear", "Clear cached gmptoday.in JSON responses"),
            ("login / logout", "Authenticate or clear daily session token"),
            ("clear / help", "Clear screen / show this command guide"),
            ("exit", "Quit IPOQuant (keeps daily session token)"),
        ]),
    ]

    for title, rows in sections:
        table = Table(title=title, title_style="bold cyan", box=box.SIMPLE_HEAVY, show_header=False)
        table.add_column("Command", style="cyan", no_wrap=True, width=18)
        table.add_column("Description")
        for cmd_name, desc in rows:
            table.add_row(cmd_name, desc)
        console.print(table)
    console.print("  [dim]Tips: press Tab for autocomplete, Up/Down arrows for history.[/dim]")


def run_repl() -> None:
    session = KiteSession()

    console.print(
        Panel(
            f"[bold cyan]IPOQuant v{__version__}[/bold cyan]  [dim]|  Zerodha Kite & IPO Research (READ-ONLY / GUARDED ORDERS)[/dim]\n"
            "[dim]Type 'help' for commands, Tab to autocomplete, or 'exit' to quit.[/dim]",
            box=box.ROUNDED,
            border_style="cyan",
        )
    )

    try:
        session.authenticate()
        cmd_dashboard(session.kite)
    except KeyboardInterrupt:
        console.print("\n[yellow]Cancelled.[/yellow]")
        return
    except TimeoutError:
        console.print("[red]Login timed out. Run again.[/red]")
        return
    except Exception as error:
        console.print(f"[red]Authentication failed: {type(error).__name__}[/red]")
        return

    auth_commands = {
        "dashboard": lambda: cmd_dashboard(session.kite),
        "holdings": lambda: cmd_holdings(session.kite),
        "funds": lambda: cmd_funds(session.kite),
        "balance": lambda: cmd_funds(session.kite),
        "cash": lambda: cmd_funds(session.kite),
        "positions": lambda: cmd_positions(session.kite),
        "orders": lambda: cmd_orders(session.kite),
        "trades": lambda: cmd_trades(session.kite),
        "pnl": lambda: cmd_pnl(session.kite),
        "portfolio-ipo": lambda: cmd_portfolio_ipo(session.kite),
        "pipo": lambda: cmd_portfolio_ipo(session.kite),
    }

    auth_arg_commands = {
        "export": lambda a: cmd_export(session.kite, a),
        "order-history": lambda a: cmd_order_history(session.kite, a),
    }

    public_commands = {
        "ipos": cmd_ipos,
        "ipo-score": cmd_ipo_score,
        "iposcore": cmd_ipo_score,
        "ipo-perf": cmd_ipo_perf,
        "ipoperf": cmd_ipo_perf,
        "ipo-accuracy": cmd_ipo_accuracy,
        "ipoacc": cmd_ipo_accuracy,
        "ipo-backtest": cmd_ipo_backtest,
        "backtest": cmd_ipo_backtest,
        "ipo-cal": cmd_ipo_cal,
        "cal": cmd_ipo_cal,
        "calc": cmd_calc,
        "allot": cmd_allot,
        "journal": cmd_journal,
        "quote": lambda a: cmd_quote(session, a),
        "live": lambda a: cmd_live(session, a),
        "indices": lambda _a: cmd_indices(),
        "search": cmd_search,
        "candles": cmd_candles,
        "chart": cmd_chart,
        "graph": cmd_chart,
        "ta": cmd_ta,
        "tradebook": cmd_tradebook,
        "options": cmd_options,
        "preview-margin": cmd_preview_margin,
        "buy": lambda a: cmd_trade("BUY", a, session=session),
        "sell": lambda a: cmd_trade("SELL", a, session=session),
        "modify": cmd_modify,
        "cancel": cmd_cancel,
        "gtt": lambda _a: cmd_gtt(),
        "gtt-add": cmd_gtt_add,
        "gtt-rm": cmd_gtt_rm,
        "alerts": lambda _a: cmd_alerts(),
        "alert-add": cmd_alert_add,
        "alert-rm": cmd_alert_rm,
        "mf": cmd_mf,
        "auctions": lambda _a: cmd_auctions(),
        "registrar": cmd_registrar,
        "report": lambda a: cmd_report(session, a),
        "web": lambda a: cmd_web(session, a),
        "notify": cmd_notify,
        "bot": lambda _a: cmd_bot(session),
        "bot-chatid": lambda _a: cmd_bot_chatid(),
        "levels": cmd_levels,
        "risk": cmd_risk,
        "mis-pnl": cmd_mis_pnl,
        "scan": cmd_scan,
        "plan": cmd_plan,
        "ijournal": cmd_ijournal,
        "watch": lambda a: cmd_watch(session, a),
        "netpnl": lambda a: cmd_netpnl(session, a),
        "kite-tui": lambda _a: cmd_kite_tui(),
        "kitetui": lambda _a: cmd_kite_tui(),
        "doctor": lambda _a: cmd_doctor(session),
        "cache-clear": lambda _a: console.print(f"[green]Cleared {clear_cache()} cached file(s).[/green]"),
    }

    read_line = _make_prompt_reader()

    while True:
        try:
            raw = read_line()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[dim]Goodbye.[/dim]")
            break

        try:
            parts = shlex.split(raw.strip())
        except ValueError:
            parts = raw.strip().split()
        if not parts:
            continue

        cmd = parts[0].lower()
        args = parts[1:]

        if cmd in {"exit", "quit"}:
            console.print("[dim]Goodbye.[/dim]")
            break
        if cmd in {"help", "?"}:
            cmd_help()
            continue
        if cmd == "clear":
            console.clear()
            continue
        if cmd == "logout":
            session.logout()
            continue
        if cmd == "login":
            try:
                session.authenticate(force_browser=True)
                cmd_dashboard(session.kite)
            except KeyboardInterrupt:
                console.print("\n[yellow]Login cancelled.[/yellow]")
            except TimeoutError:
                console.print("[red]Login timed out. Try 'login' again.[/red]")
            except Exception as error:
                console.print(f"[red]Login failed: {type(error).__name__}[/red]")
            continue

        public_handler = public_commands.get(cmd)
        if public_handler:
            try:
                public_handler(args)
            except TokenException:
                session.invalidate_local()
                console.print("[red]Session expired. Type 'login' to re-authenticate.[/red]")
            except KeyboardInterrupt:
                console.print("\n[yellow]Command cancelled.[/yellow]")
            except Exception as error:
                console.print(f"[red]Error running '{cmd}': {type(error).__name__}[/red]")
            continue

        handler = auth_commands.get(cmd)
        arg_handler = auth_arg_commands.get(cmd)
        if not handler and not arg_handler:
            console.print(f"[yellow]Unknown command:[/yellow] {cmd}  [dim](type 'help')[/dim]")
            continue

        if not session.is_authenticated:
            console.print("[yellow]Not logged in. Run 'login' first or 'exit'.[/yellow]")
            continue

        try:
            if arg_handler:
                arg_handler(args)
            else:
                handler()
        except TokenException:
            session.invalidate_local()
            console.print("[red]Session expired. Type 'login' to re-authenticate.[/red]")
        except KeyboardInterrupt:
            console.print("\n[yellow]Command cancelled.[/yellow]")
        except Exception as error:
            console.print(f"[red]Error running '{cmd}': {type(error).__name__}[/red]")
