from .formatting import console, fmt_inr, normalize_symbol, render_compact_card, to_float, to_int
from .kite_free import _run_kite_json, cmd_preview_margin

VALID_PRODUCTS = {"CNC", "MIS", "NRML", "MTF"}
VALID_VARIETIES = {"regular", "amo", "co", "iceberg", "auction"}


def build_order_cmd(
    side: str,
    exchange: str,
    tradingsymbol: str,
    qty: int,
    price: float | None,
    product: str,
    variety: str = "regular",
    confirm: bool = False,
) -> list[str]:
    """Build a safe `kite orders place` argument list. Dry-runs unless confirm=True."""
    order_type = "LIMIT" if (price is not None and price > 0) else "MARKET"
    cmd = [
        "orders",
        "place",
        "--variety",
        variety,
        "--exchange",
        exchange,
        "--tradingsymbol",
        tradingsymbol,
        "--transaction-type",
        side.upper(),
        "--order-type",
        order_type,
        "--quantity",
        str(qty),
        "--product",
        product.upper(),
        "--validity",
        "DAY",
    ]
    if order_type == "LIMIT":
        cmd.extend(["--price", str(price)])
    else:
        cmd.extend(["--market-protection", "-1"])

    cmd.append("--confirm" if confirm else "--dry-run")
    return cmd


def build_modify_cmd(
    order_id: str,
    price: float | None = None,
    qty: int | None = None,
    variety: str = "regular",
    confirm: bool = False,
) -> list[str]:
    """Build a safe `kite orders modify` argument list. Dry-runs unless confirm=True."""
    cmd = ["orders", "modify", "--variety", variety, "--order-id", order_id]
    if price is not None:
        cmd.extend(["--price", str(price)])
    if qty is not None:
        cmd.extend(["--quantity", str(qty)])
    cmd.append("--confirm" if confirm else "--dry-run")
    return cmd


def _parse_trade_args(args: list[str]):
    """Parse `<SYM> <QTY> [PRICE|MARKET] [CNC|MIS|NRML] [--variety V] [--live]`."""
    live = False
    variety = "regular"
    pos: list[str] = []

    i = 0
    while i < len(args):
        tok = args[i]
        low = tok.lower()
        if low == "--live":
            live = True
            i += 1
        elif low == "--variety" and i + 1 < len(args):
            variety = args[i + 1].lower()
            i += 2
        else:
            pos.append(tok)
            i += 1

    if len(pos) < 2:
        return None
    if variety not in VALID_VARIETIES:
        raise ValueError(f"Variety must be one of: {', '.join(sorted(VALID_VARIETIES))}")

    sym_full = normalize_symbol(pos[0])
    exch, tradingsym = sym_full.split(":", 1)

    qty = int(pos[1])
    if qty <= 0:
        raise ValueError("Quantity must be positive.")

    price: float | None = None
    product = "CNC"

    if len(pos) >= 3:
        third = pos[2].upper()
        if third == "MARKET" or third == "MKT":
            price = None
        elif third in VALID_PRODUCTS:
            product = third
        else:
            price = float(pos[2])
            if price < 0:
                raise ValueError("Price cannot be negative.")
            if price == 0:
                price = None

    if len(pos) >= 4:
        product = pos[3].upper()

    if product not in VALID_PRODUCTS:
        raise ValueError(f"Product must be one of: {', '.join(sorted(VALID_PRODUCTS))}")

    return sym_full, exch, tradingsym, qty, price, product, variety, live


def check_preflight(session, side: str, tradingsymbol: str, qty: int, product: str, est_cost: float = 0.0) -> tuple[bool, list[str]]:
    """Verify holdings for CNC SELL and cash balance for BUY before sending an order.

    Returns (allowed_for_live, warnings).
    """
    warnings: list[str] = []
    allowed = True
    if not session or not session.is_authenticated:
        return True, ["Not logged in to Kite Connect — skipping holdings/balance pre-flight check."]

    side_u = side.upper()
    prod_u = product.upper()
    sym_u = tradingsymbol.upper()

    if side_u == "SELL" and prod_u == "CNC":
        try:
            holdings = session.kite.holdings()
            match = next((h for h in holdings if str(h.get("tradingsymbol", "")).upper() == sym_u), None)
            held_qty = (to_int(match.get("quantity")) + to_int(match.get("t1_quantity"))) if match else 0
            pending_sell = 0
            try:
                for o in session.kite.orders():
                    if (
                        str(o.get("tradingsymbol", "")).upper() == sym_u
                        and str(o.get("transaction_type", "")).upper() == "SELL"
                        and str(o.get("product", "")).upper() == "CNC"
                        and str(o.get("status", "")).upper() in {"OPEN", "TRIGGER PENDING", "MODIFY PENDING"}
                    ):
                        pending_sell += max(0, to_int(o.get("quantity")) - to_int(o.get("filled_quantity")))
            except Exception:
                pass
            available = max(0, held_qty - pending_sell)
            if available < qty:
                extra = f" ({pending_sell} already in open sell orders)" if pending_sell > 0 else ""
                warnings.append(
                    f"Insufficient holdings: you hold {held_qty} share(s) of {sym_u}{extra}, cannot sell {qty} CNC."
                )
                allowed = False
        except Exception as err:
            warnings.append(f"Could not verify holdings ({type(err).__name__}).")

    if side_u == "BUY" and est_cost > 0:
        try:
            eq = session.kite.margins("equity") or {}
            avail = to_float((eq.get("available") or {}).get("cash"))
            net = to_float(eq.get("net"))
            usable = max(avail, net)
            if usable < est_cost:
                warnings.append(
                    f"Low balance: available {fmt_inr(usable)} < estimated order value {fmt_inr(est_cost)}."
                )
                allowed = False
        except Exception as err:
            warnings.append(f"Could not verify funds ({type(err).__name__}).")

    return allowed, warnings


def cmd_trade(side: str, args: list[str], session=None) -> None:
    side_u = side.upper()
    example = f"{side.lower()} CARLINDIA 1 500 CNC"
    if not args:
        console.print(
            f"[yellow]Usage:[/yellow] {side.lower()} <SYM> <QTY> [PRICE|MARKET] [CNC|MIS|NRML] [--variety V] [--live]\n"
            f"[dim]Dry-run: {example}   |   Live (asks CONFIRM): {example} --live[/dim]"
        )
        return

    try:
        parsed = _parse_trade_args(args)
    except ValueError as err:
        console.print(f"[red]Invalid arguments:[/red] {err}")
        return

    if parsed is None:
        console.print(f"[yellow]Usage:[/yellow] {side.lower()} <SYM> <QTY> [PRICE|MARKET] [CNC|MIS|NRML] [--live]")
        return

    sym_full, exch, tradingsym, qty, price, product, variety, live = parsed
    order_type = "LIMIT" if price else "MARKET"

    # 1. Pre-flight holdings / balance check (catches selling unowned CNC shares or unfunded CNC buys)
    est_cost = (price * qty) if (price and side_u == "BUY" and product == "CNC") else 0.0
    allowed, warnings = check_preflight(session, side_u, tradingsym, qty, product, est_cost=est_cost)
    for w in warnings:
        console.print(f"[bold red]PRE-FLIGHT CHECK:[/bold red] {w}" if not allowed else f"[dim]Note: {w}[/dim]")

    # 2. Always show required margin & estimated charges first
    preview_args = [side_u, sym_full, str(qty), str(price if price else 0), product]
    cmd_preview_margin(preview_args)

    # 3. Always run a dry-run request first
    dry_cmd = build_order_cmd(side_u, exch, tradingsym, qty, price, product, variety, confirm=False)
    dry_resp = _run_kite_json(dry_cmd)
    if dry_resp is None:
        return

    side_color = "green" if side_u == "BUY" else "red"
    render_compact_card(
        f"Order Summary | [{side_color}]{side_u}[/{side_color}] {qty} {sym_full}",
        [
            ("Order Type", order_type),
            ("Price", fmt_inr(price) if price else "MARKET (auto protection)"),
            ("Product / Variety", f"{product} / {variety}"),
            ("Pre-flight", "[bold green]OK[/bold green]" if allowed else "[bold red]BLOCKED[/bold red]"),
            ("Mode", "[bold red]LIVE[/bold red]" if live else "[yellow]DRY RUN[/yellow]"),
        ],
    )

    if not live:
        if not allowed:
            console.print("  [red]Dry-run only — pre-flight failed, so a live order would be blocked/rejected.[/red]")
        else:
            console.print("  [dim]Dry-run complete. No order was placed. Add --live to send (requires typing CONFIRM).[/dim]")
        return

    if not allowed:
        console.print("[bold red]Blocked:[/bold red] Live order aborted because pre-flight holdings/balance check failed.")
        return

    # 4. Explicit interactive confirmation gate before any live write
    console.print(
        f"[bold red]WARNING:[/bold red] This will place a REAL {side_u} order on your Zerodha account."
    )
    try:
        answer = console.input("[bold yellow]Type CONFIRM to execute (anything else cancels): [/bold yellow]").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("\n[yellow]Order cancelled.[/yellow]")
        return

    if answer != "CONFIRM":
        console.print("[yellow]Order cancelled (did not receive exact CONFIRM).[/yellow]")
        return

    live_cmd = build_order_cmd(side_u, exch, tradingsym, qty, price, product, variety, confirm=True)
    resp = _run_kite_json(live_cmd)
    if resp is None:
        return

    order_id = resp.get("order_id") if isinstance(resp, dict) else None
    if order_id:
        console.print(f"[bold green]Order placed![/bold green] Order ID: [cyan]{order_id}[/cyan]")
    else:
        console.print(f"[green]Response:[/green] {resp}")


def cmd_cancel(args: list[str]) -> None:
    if not args:
        console.print(
            "[yellow]Usage:[/yellow] cancel <ORDER_ID> [--variety regular|amo] [--live]\n"
            "[dim]Dry-runs by default; add --live and type CONFIRM to cancel a real order.[/dim]"
        )
        return

    live = False
    variety = "regular"
    order_id = None
    i = 0
    while i < len(args):
        low = args[i].lower()
        if low == "--live":
            live = True
            i += 1
        elif low == "--variety" and i + 1 < len(args):
            variety = args[i + 1].lower()
            i += 2
        elif order_id is None:
            order_id = args[i]
            i += 1
        else:
            i += 1

    if not order_id:
        console.print("[yellow]Provide an ORDER_ID to cancel.[/yellow]")
        return
    if variety not in VALID_VARIETIES:
        console.print(f"[red]Invalid variety:[/red] {variety}")
        return

    dry = _run_kite_json(["orders", "cancel", "--variety", variety, "--order-id", order_id, "--dry-run"])
    if dry is None:
        return

    if not live:
        console.print(f"[yellow]DRY RUN:[/yellow] Would cancel order [cyan]{order_id}[/cyan] ({variety}). Add --live to execute.")
        return

    try:
        answer = console.input(f"[bold yellow]Type CONFIRM to cancel order {order_id}: [/bold yellow]").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("\n[yellow]Cancel aborted.[/yellow]")
        return

    if answer != "CONFIRM":
        console.print("[yellow]Cancel aborted.[/yellow]")
        return

    resp = _run_kite_json(["orders", "cancel", "--variety", variety, "--order-id", order_id, "--confirm"])
    if resp is not None:
        console.print(f"[bold green]Cancelled order {order_id}.[/bold green]")


def cmd_modify(args: list[str]) -> None:
    if not args:
        console.print(
            "[yellow]Usage:[/yellow] modify <ORDER_ID> [--price P] [--qty Q] [--variety V] [--live]\n"
            "[dim]Dry-runs by default; add --live and type CONFIRM to modify a real order.[/dim]"
        )
        return

    live = False
    variety = "regular"
    order_id = None
    price: float | None = None
    qty: int | None = None
    i = 0
    while i < len(args):
        low = args[i].lower()
        if low == "--live":
            live = True
            i += 1
        elif low == "--variety" and i + 1 < len(args):
            variety = args[i + 1].lower()
            i += 2
        elif low == "--price" and i + 1 < len(args):
            try:
                price = float(args[i + 1])
            except ValueError:
                console.print("[red]Invalid price.[/red]")
                return
            i += 2
        elif low in {"--qty", "--quantity"} and i + 1 < len(args):
            try:
                qty = int(args[i + 1])
            except ValueError:
                console.print("[red]Invalid quantity.[/red]")
                return
            i += 2
        elif order_id is None:
            order_id = args[i]
            i += 1
        else:
            i += 1

    if not order_id or (price is None and qty is None):
        console.print("[yellow]Provide ORDER_ID and at least one of --price or --qty.[/yellow]")
        return
    if variety not in VALID_VARIETIES:
        console.print(f"[red]Invalid variety:[/red] {variety}")
        return
    if (price is not None and price <= 0) or (qty is not None and qty <= 0):
        console.print("[red]Price and quantity must be positive.[/red]")
        return

    dry = _run_kite_json(build_modify_cmd(order_id, price=price, qty=qty, variety=variety, confirm=False))
    if dry is None:
        return

    changes = []
    if price is not None:
        changes.append(f"price={fmt_inr(price)}")
    if qty is not None:
        changes.append(f"qty={qty}")

    if not live:
        console.print(f"[yellow]DRY RUN:[/yellow] Would modify order [cyan]{order_id}[/cyan] ({', '.join(changes)}). Add --live to execute.")
        return

    try:
        answer = console.input(f"[bold yellow]Type CONFIRM to modify order {order_id} ({', '.join(changes)}): [/bold yellow]").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("\n[yellow]Modify aborted.[/yellow]")
        return

    if answer != "CONFIRM":
        console.print("[yellow]Modify aborted.[/yellow]")
        return

    resp = _run_kite_json(build_modify_cmd(order_id, price=price, qty=qty, variety=variety, confirm=True))
    if resp is not None:
        console.print(f"[bold green]Modified order {order_id}.[/bold green]")


VALID_ALERT_OPS = {"<=", ">=", "<", ">", "=="}


def build_alert_create_cmd(name: str, lhs: str, operator: str, value: float, confirm: bool = False) -> list[str]:
    """Build a safe `kite alerts create` argument list. Dry-runs unless confirm=True."""
    cmd = [
        "alerts", "create",
        "--name", name,
        "--lhs", lhs,
        "--operator", operator,
        "--value", str(value),
        "--confirm" if confirm else "--dry-run",
    ]
    return cmd


def cmd_alert_add(args: list[str]) -> None:
    """Usage: alert-add <SYM> <OP> <VALUE> [NAME] [--live]"""
    live = "--live" in [a.lower() for a in args]
    pos = [a for a in args if a.lower() != "--live"]
    if len(pos) < 3:
        console.print(
            "[yellow]Usage:[/yellow] alert-add <SYM> <OP> <VALUE> [NAME] [--live]\n"
            "[dim]Example: alert-add CARLINDIA >= 520 \"Carlsberg target\"[/dim]"
        )
        return

    sym_full = normalize_symbol(pos[0])
    op = pos[1]
    if op not in VALID_ALERT_OPS:
        console.print(f"[red]Operator must be one of:[/red] {', '.join(sorted(VALID_ALERT_OPS))}")
        return
    try:
        value = float(pos[2])
    except ValueError:
        console.print("[red]Value must be numeric.[/red]")
        return

    name = " ".join(pos[3:]).strip() or f"{sym_full.split(':')[-1]} {op} {value}"
    dry = _run_kite_json(build_alert_create_cmd(name, sym_full, op, value, confirm=False))
    if dry is None:
        return

    if not live:
        console.print(f"[yellow]DRY RUN:[/yellow] Alert '{name}': {sym_full} {op} {value}. Add --live to create.")
        return

    try:
        answer = console.input(f"[bold yellow]Type CONFIRM to create alert '{name}' ({sym_full} {op} {value}): [/bold yellow]").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("\n[yellow]Aborted.[/yellow]")
        return
    if answer != "CONFIRM":
        console.print("[yellow]Aborted.[/yellow]")
        return

    resp = _run_kite_json(build_alert_create_cmd(name, sym_full, op, value, confirm=True))
    if resp is not None:
        console.print(f"[bold green]Alert created![/bold green] {name}")


def cmd_alert_rm(args: list[str]) -> None:
    """Usage: alert-rm <UUID> [--live]"""
    live = "--live" in [a.lower() for a in args]
    pos = [a for a in args if a.lower() != "--live"]
    if not pos:
        console.print("[yellow]Usage:[/yellow] alert-rm <UUID> [--live]")
        return
    uuid = pos[0]
    dry = _run_kite_json(["alerts", "delete", uuid, "--dry-run"])
    if dry is None:
        return
    if not live:
        console.print(f"[yellow]DRY RUN:[/yellow] Would delete alert [cyan]{uuid}[/cyan]. Add --live to execute.")
        return
    try:
        answer = console.input(f"[bold yellow]Type CONFIRM to delete alert {uuid}: [/bold yellow]").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("\n[yellow]Aborted.[/yellow]")
        return
    if answer != "CONFIRM":
        console.print("[yellow]Aborted.[/yellow]")
        return
    resp = _run_kite_json(["alerts", "delete", uuid, "--confirm"])
    if resp is not None:
        console.print(f"[bold green]Deleted alert {uuid}.[/bold green]")


def cmd_gtt_add(args: list[str]) -> None:
    """Usage: gtt-add <BUY|SELL> <SYM> <QTY> <TRIGGER> <PRICE> [CNC|NRML|MTF] [--live]"""
    import json
    import os
    import tempfile

    live = "--live" in [a.lower() for a in args]
    pos = [a for a in args if a.lower() != "--live"]
    if len(pos) < 5:
        console.print(
            "[yellow]Usage:[/yellow] gtt-add <BUY|SELL> <SYM> <QTY> <TRIGGER> <PRICE> [CNC|NRML|MTF] [--live]\n"
            "[dim]Example: gtt-add SELL CARLINDIA 35 480 479 CNC[/dim]"
        )
        return

    side = pos[0].upper()
    if side not in {"BUY", "SELL"}:
        console.print("[red]Side must be BUY or SELL.[/red]")
        return
    sym_full = normalize_symbol(pos[1])
    exch, tradingsym = sym_full.split(":", 1)
    try:
        qty = int(pos[2])
        trigger = float(pos[3])
        price = float(pos[4])
    except ValueError:
        console.print("[red]Qty must be integer; trigger and price must be numeric.[/red]")
        return
    product = pos[5].upper() if len(pos) >= 6 else "CNC"
    if qty <= 0 or trigger <= 0 or price <= 0 or product not in {"CNC", "NRML", "MTF"}:
        console.print("[red]Positive qty/trigger/price and product in CNC/NRML/MTF required.[/red]")
        return

    ltp_data = _run_kite_json(["market", "ltp", sym_full])
    last_price = 0.0
    if isinstance(ltp_data, dict) and isinstance(ltp_data.get(sym_full), dict):
        last_price = to_float(ltp_data[sym_full].get("last_price"))
    if last_price <= 0:
        console.print(f"[red]Could not fetch current LTP for {sym_full} (required for GTT).[/red]")
        return

    condition = {
        "exchange": exch,
        "tradingsymbol": tradingsym,
        "trigger_values": [trigger],
        "last_price": last_price,
    }
    orders = [{
        "exchange": exch,
        "tradingsymbol": tradingsym,
        "transaction_type": side,
        "quantity": qty,
        "order_type": "LIMIT",
        "product": product,
        "price": price,
    }]

    c_path = o_path = None
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as cf:
            json.dump(condition, cf)
            c_path = cf.name
        with tempfile.NamedTemporaryFile("w", suffix=".json", encoding="utf-8", delete=False) as of:
            json.dump(orders, of)
            o_path = of.name

        base_cmd = ["gtt", "place", "--type", "single", "--condition-file", c_path, "--orders-file", o_path]
        dry = _run_kite_json([*base_cmd, "--dry-run"])
        if dry is None:
            return

        render_compact_card(
            f"GTT Summary | {side} {qty} {sym_full}",
            [
                ("Last Price (LTP)", fmt_inr(last_price)),
                ("Trigger Price", fmt_inr(trigger)),
                ("Limit Order Price", fmt_inr(price)),
                ("Product", product),
                ("Mode", "[bold red]LIVE[/bold red]" if live else "[yellow]DRY RUN[/yellow]"),
            ],
        )

        if not live:
            console.print("  [dim]Dry-run complete. Add --live to place GTT (requires typing CONFIRM).[/dim]")
            return

        try:
            answer = console.input("[bold yellow]Type CONFIRM to place this live GTT: [/bold yellow]").strip()
        except (EOFError, KeyboardInterrupt):
            console.print("\n[yellow]Aborted.[/yellow]")
            return
        if answer != "CONFIRM":
            console.print("[yellow]Aborted.[/yellow]")
            return

        resp = _run_kite_json([*base_cmd, "--confirm"])
        if resp is not None:
            console.print(f"[bold green]GTT placed![/bold green] {resp}")
    finally:
        for p in (c_path, o_path):
            if p and os.path.exists(p):
                os.unlink(p)


def cmd_gtt_rm(args: list[str]) -> None:
    """Usage: gtt-rm <TRIGGER_ID> [--live]"""
    live = "--live" in [a.lower() for a in args]
    pos = [a for a in args if a.lower() != "--live"]
    if not pos:
        console.print("[yellow]Usage:[/yellow] gtt-rm <TRIGGER_ID> [--live]")
        return
    tid = pos[0]
    dry = _run_kite_json(["gtt", "delete", "--trigger-id", tid, "--dry-run"])
    if dry is None:
        return
    if not live:
        console.print(f"[yellow]DRY RUN:[/yellow] Would delete GTT [cyan]{tid}[/cyan]. Add --live to execute.")
        return
    try:
        answer = console.input(f"[bold yellow]Type CONFIRM to delete GTT {tid}: [/bold yellow]").strip()
    except (EOFError, KeyboardInterrupt):
        console.print("\n[yellow]Aborted.[/yellow]")
        return
    if answer != "CONFIRM":
        console.print("[yellow]Aborted.[/yellow]")
        return
    resp = _run_kite_json(["gtt", "delete", "--trigger-id", tid, "--confirm"])
    if resp is not None:
        console.print(f"[bold green]Deleted GTT {tid}.[/bold green]")
