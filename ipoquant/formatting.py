from rich import box
from rich.console import Console
from rich.panel import Panel
from rich.table import Table

console = Console()


def to_float(value) -> float:
    try:
        return float(value or 0.0)
    except (TypeError, ValueError):
        return 0.0


def to_int(value) -> int:
    try:
        return int(value or 0)
    except (TypeError, ValueError):
        return 0


def fmt_inr(value: float, signed: bool = False) -> str:
    amount = to_float(value)
    if signed:
        prefix = "+" if amount > 0 else ("-" if amount < 0 else "")
        return f"{prefix}\u20b9{abs(amount):,.2f}"
    prefix = "-" if amount < 0 else ""
    return f"{prefix}\u20b9{abs(amount):,.2f}"


def fmt_pnl(value: float, signed: bool = True) -> str:
    amount = to_float(value)
    text = fmt_inr(amount, signed=signed)
    if amount > 0:
        return f"[green]{text}[/green]"
    if amount < 0:
        return f"[red]{text}[/red]"
    return f"[dim]{text}[/dim]"


def fmt_pct(value: float, suffix: str = "%") -> str:
    amount = to_float(value)
    text = f"{amount:+.2f}{suffix}" if amount != 0 else f"0.00{suffix}"
    if amount > 0:
        return f"[green]{text}[/green]"
    if amount < 0:
        return f"[red]{text}[/red]"
    return f"[dim]{text}[/dim]"


def fmt_side(side: str) -> str:
    upper = (side or "").upper()
    if upper == "BUY":
        return "[green]BUY[/green]"
    if upper == "SELL":
        return "[red]SELL[/red]"
    return upper or "-"


def fmt_status(status: str) -> str:
    upper = (status or "").upper()
    if upper in {"COMPLETE", "ALLOTTED"}:
        return f"[green]{upper}[/green]"
    if upper in {
        "OPEN",
        "TRIGGER PENDING",
        "VALIDATION PENDING",
        "PUT ORDER REQ RECEIVED",
        "MODIFY PENDING",
        "APPLIED",
        "LISTED",
    }:
        return f"[yellow]{upper}[/yellow]"
    if upper in {"REJECTED", "CANCELLED", "REFUNDED"}:
        return f"[red]{upper}[/red]"
    return upper or "-"


def fmt_time(value) -> str:
    if not value:
        return "-"
    text = str(value)
    return text[11:19] if len(text) >= 19 and " " in text else text


def normalize_symbol(sym: str) -> str:
    clean = sym.strip().upper()
    return clean if ":" in clean else f"NSE:{clean}"


def render_compact_card(title: str, rows: list[tuple[str, str]]) -> None:
    grid = Table.grid(padding=(0, 2))
    grid.add_column(style="dim", no_wrap=True)
    grid.add_column(justify="right")
    for label, value in rows:
        grid.add_row(label, value)
    console.print(
        Panel(
            grid,
            title=f"[bold cyan]{title}[/bold cyan]",
            title_align="left",
            box=box.ROUNDED,
            border_style="cyan",
            expand=False,
        )
    )
