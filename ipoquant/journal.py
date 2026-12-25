import json
from datetime import date

from rich import box
from rich.table import Table

from .config import JOURNAL_FILE
from .formatting import console, fmt_inr, fmt_pnl, fmt_status, render_compact_card, to_float, to_int

VALID_STATUSES = {"applied", "allotted", "refunded", "listed", "sold"}


def _load_journal() -> list[dict]:
    if not JOURNAL_FILE.exists():
        return []
    try:
        data = json.loads(JOURNAL_FILE.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except Exception:
        return []


def _save_journal(entries: list[dict]) -> None:
    JOURNAL_FILE.write_text(json.dumps(entries, indent=2), encoding="utf-8")


def _next_id(entries: list[dict]) -> int:
    return max((to_int(e.get("id")) for e in entries), default=0) + 1


def _entry_pnl(entry: dict) -> float | None:
    status = str(entry.get("status", "")).lower()
    if status not in {"sold", "listed"} or entry.get("exit_price") is None:
        return None
    shares = to_int(entry.get("lots")) * to_int(entry.get("lot_size"))
    return (to_float(entry.get("exit_price")) - to_float(entry.get("price"))) * shares


def cmd_journal(args: list[str]) -> None:
    entries = _load_journal()
    action = args[0].lower() if args else "list"

    if action == "add":
        if len(args) < 5:
            console.print(
                "[yellow]Usage:[/yellow] journal add <name> <lots> <lot_size> <price> [retail|snii|bnii]\n"
                "[dim]Example: journal add Transline 1 56 265 retail[/dim]"
            )
            return
        try:
            name = args[1]
            lots = int(args[2])
            lot_size = int(args[3])
            price = float(args[4])
            category = args[5].lower() if len(args) >= 6 else "retail"
        except ValueError:
            console.print("[red]Invalid numbers. Example: journal add Transline 1 56 265 retail[/red]")
            return

        if lots <= 0 or lot_size <= 0 or price <= 0:
            console.print("[red]Lots, lot size, and price must be positive.[/red]")
            return

        entry = {
            "id": _next_id(entries),
            "date": date.today().isoformat(),
            "name": name,
            "lots": lots,
            "lot_size": lot_size,
            "price": price,
            "amount": round(lots * lot_size * price, 2),
            "category": category.upper(),
            "status": "applied",
            "exit_price": None,
        }
        entries.append(entry)
        _save_journal(entries)
        console.print(f"[green]Added #{entry['id']}:[/green] {name} — {fmt_inr(entry['amount'])} ({entry['category']})")
        return

    if action == "status":
        if len(args) < 3:
            console.print(
                "[yellow]Usage:[/yellow] journal status <id> <applied|allotted|refunded|listed|sold> [exit_price]"
            )
            return
        try:
            target_id = int(args[1])
            new_status = args[2].lower()
            exit_price = float(args[3]) if len(args) >= 4 else None
        except ValueError:
            console.print("[red]Invalid ID or exit price.[/red]")
            return

        if new_status not in VALID_STATUSES:
            console.print(f"[yellow]Valid statuses:[/yellow] {', '.join(sorted(VALID_STATUSES))}")
            return

        match = next((e for e in entries if to_int(e.get("id")) == target_id), None)
        if not match:
            console.print(f"[dim]Entry #{target_id} not found.[/dim]")
            return
        match["status"] = new_status
        if exit_price is not None:
            match["exit_price"] = exit_price
        _save_journal(entries)
        console.print(f"[green]Updated #{target_id}[/green] -> {fmt_status(new_status)}")
        return

    if action in {"rm", "remove", "del"}:
        if len(args) < 2:
            console.print("[yellow]Usage:[/yellow] journal rm <id>")
            return
        try:
            target_id = int(args[1])
        except ValueError:
            console.print("[red]Invalid ID.[/red]")
            return
        new_entries = [e for e in entries if to_int(e.get("id")) != target_id]
        if len(new_entries) == len(entries):
            console.print(f"[dim]Entry #{target_id} not found.[/dim]")
            return
        _save_journal(new_entries)
        console.print(f"[yellow]Removed entry #{target_id}.[/yellow]")
        return

    if action == "summary":
        total = len(entries)
        allotted = sum(1 for e in entries if str(e.get("status", "")).lower() in {"allotted", "listed", "sold"})
        refunded = sum(1 for e in entries if str(e.get("status", "")).lower() == "refunded")
        pending = sum(1 for e in entries if str(e.get("status", "")).lower() == "applied")
        blocked = sum(to_float(e.get("amount")) for e in entries if str(e.get("status", "")).lower() == "applied")
        pnls = [p for e in entries if (p := _entry_pnl(e)) is not None]
        hit_rate = f"{allotted / (allotted + refunded) * 100:.1f}%" if (allotted + refunded) > 0 else "-"
        render_compact_card(
            "IPO Application Journal Summary",
            [
                ("Total Applications", str(total)),
                ("Pending / Applied", str(pending)),
                ("Allotted", str(allotted)),
                ("Refunded", str(refunded)),
                ("Hit Rate", hit_rate),
                ("Capital Blocked", fmt_inr(blocked)),
                ("Realised Gross P&L", fmt_pnl(sum(pnls)) if pnls else "[dim]-[/dim]"),
            ],
        )
        return

    if not entries:
        console.print("[dim]Journal is empty. Add one with: journal add Transline 1 56 265 retail[/dim]")
        return

    if console.width < 100:
        console.print("[bold cyan]IPOQuant | Application Journal[/bold cyan]")
        for e in entries:
            pnl = _entry_pnl(e)
            render_compact_card(
                f"#{e.get('id')} {e.get('name', '-')} | {fmt_status(e.get('status'))}",
                [
                    ("Date / Cat.", f"{e.get('date', '-')} | {e.get('category', '-')}"),
                    ("Lots @ Price", f"{e.get('lots')} x {e.get('lot_size')} @ {fmt_inr(e.get('price'))}"),
                    ("Amount", fmt_inr(e.get("amount"))),
                    ("Exit / P&L", f"{fmt_inr(e.get('exit_price'))} ({fmt_pnl(pnl)})" if pnl is not None else "[dim]-[/dim]"),
                ],
            )
    else:
        table = Table(title="IPOQuant | Application Journal", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("ID", style="dim", justify="right", no_wrap=True)
        table.add_column("Date", style="dim", no_wrap=True)
        table.add_column("IPO", style="cyan", no_wrap=True)
        table.add_column("Cat.", style="dim", no_wrap=True)
        table.add_column("Qty", justify="right", no_wrap=True)
        table.add_column("Price", justify="right", no_wrap=True)
        table.add_column("Amount", justify="right", no_wrap=True)
        table.add_column("Status", no_wrap=True)
        table.add_column("P&L", justify="right", no_wrap=True)

        for e in entries:
            pnl = _entry_pnl(e)
            qty = to_int(e.get("lots")) * to_int(e.get("lot_size"))
            table.add_row(
                str(e.get("id")),
                str(e.get("date", "-")),
                str(e.get("name", "-")),
                str(e.get("category", "-")),
                str(qty),
                fmt_inr(e.get("price")),
                fmt_inr(e.get("amount")),
                fmt_status(e.get("status")),
                fmt_pnl(pnl) if pnl is not None else "[dim]-[/dim]",
            )
        console.print(table)
    console.print("  [dim]Commands: journal add | journal status <id> <state> \\[exit] | journal summary | journal rm <id>[/dim]")
