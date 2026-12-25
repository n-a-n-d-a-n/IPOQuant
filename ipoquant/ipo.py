import re
import statistics
from datetime import date, datetime

import requests
from rich import box
from rich.table import Table

from .cache import fetch_json_cached
from .config import (
    EXPORTS_DIR,
    GMPTODAY_ACCURACY_URL,
    GMPTODAY_GMP_URL,
    GMPTODAY_PERF_URL,
)
from .formatting import console, fmt_inr, fmt_pct, fmt_pnl, render_compact_card, to_float, to_int


def _parse_force(args: list[str]) -> tuple[list[str], bool]:
    cleaned = []
    force = False
    for a in args:
        if a.lower() in {"--refresh", "-r", "refresh"}:
            force = True
        else:
            cleaned.append(a)
    return cleaned, force


def _parse_iso_date(value) -> date | None:
    if not value:
        return None
    try:
        return datetime.strptime(str(value)[:10], "%Y-%m-%d").date()
    except ValueError:
        return None


def _score_ipo(ipo: dict, over_pred_pct: float = 57.0) -> tuple[int, str, list[str]]:
    """Compute a transparent 0-100 conviction/risk score from public feed metrics."""
    score = 50
    notes: list[str] = []

    est_gain = ipo.get("est_listing_gain_pct")
    if est_gain is not None:
        g = to_float(est_gain)
        if g >= 25:
            score += 22
            notes.append(f"strong GMP (+{g:.1f}%)")
        elif g >= 10:
            score += 14
            notes.append(f"moderate GMP (+{g:.1f}%)")
        elif g > 0:
            score += 6
            notes.append(f"mild GMP (+{g:.1f}%)")
        else:
            score -= 18
            notes.append(f"flat/neg GMP ({g:.1f}%)")

    sources = to_int(ipo.get("gmp_sources"))
    if sources >= 5:
        score += 10
        notes.append(f"{sources} trackers")
    elif sources >= 3:
        score += 5
        notes.append(f"{sources} trackers")
    elif sources > 0:
        score -= 5
        notes.append(f"thin coverage ({sources} src)")

    gmp_med = ipo.get("gmp_median")
    gmp_min = ipo.get("gmp_min")
    gmp_max = ipo.get("gmp_max")
    if gmp_med is not None and gmp_min is not None and gmp_max is not None and to_float(gmp_med) > 0:
        spread_ratio = (to_float(gmp_max) - to_float(gmp_min)) / to_float(gmp_med)
        if spread_ratio <= 0.35:
            score += 8
            notes.append("tight GMP agreement")
        elif spread_ratio >= 1.0:
            score -= 12
            notes.append("wide GMP disagreement")

    ipo_type = str(ipo.get("type", "")).lower()
    if ipo_type == "mainboard":
        score += 5
        notes.append("Mainboard liquidity")
    elif ipo_type == "sme":
        score -= 10
        notes.append("SME liquidity/lot risk")

    if over_pred_pct >= 55:
        score -= 5
        notes.append(f"GMP over-predicts {over_pred_pct:.0f}% of time")

    score = max(0, min(100, score))
    if score >= 70:
        label = "[bold green]HIGH[/bold green]"
    elif score >= 50:
        label = "[yellow]MODERATE[/yellow]"
    else:
        label = "[red]CAUTIOUS[/red]"
    return score, label, notes


def cmd_ipos(args: list[str] | None = None) -> None:
    _, force = _parse_force(args or [])
    try:
        data, src = fetch_json_cached(GMPTODAY_GMP_URL, "gmp", force_refresh=force)
    except requests.RequestException as error:
        console.print(f"[red]Could not fetch IPO feed: {type(error).__name__}[/red]")
        return

    ipos = data.get("ipos") or []
    if not ipos:
        console.print("[dim]No IPO entries available in the feed right now.[/dim]")
        return

    if console.width < 108:
        console.print("[bold cyan]IPOQuant | Upcoming & Open IPOs[/bold cyan]")
        for ipo in ipos:
            gmp_med = ipo.get("gmp_median")
            gmp_min = ipo.get("gmp_min")
            gmp_max = ipo.get("gmp_max")
            gmp_src = ipo.get("gmp_sources")
            gmp_text = (
                f"{fmt_pnl(gmp_med)} (range {fmt_inr(gmp_min)}–{fmt_inr(gmp_max)}, {gmp_src} src)"
                if gmp_med is not None
                else "[dim]-[/dim]"
            )
            est = ipo.get("est_listing_gain_pct")
            sub = ipo.get("subscription")
            render_compact_card(
                f"{ipo.get('name', '-')} ({ipo.get('type', '-')})",
                [
                    ("Status", str(ipo.get("status", "-"))),
                    ("Bidding", str(ipo.get("bidding", "-"))),
                    ("Price Band", fmt_inr(ipo.get("price_band")) if ipo.get("price_band") is not None else "-"),
                    ("Lot / Min", f"{to_int(ipo.get('lot_size'))} / {fmt_inr(ipo.get('min_investment'))}"),
                    ("Issue Size", str(ipo.get("issue_size") or "-")),
                    ("GMP Median", gmp_text),
                    ("Est. Gain", fmt_pct(est) if est is not None else "[dim]-[/dim]"),
                    ("Subscription", f"{sub}x" if sub is not None else "[dim]-[/dim]"),
                ],
            )
    else:
        table = Table(title="IPOQuant | Upcoming & Open IPOs", title_style="bold cyan", box=box.ROUNDED)
        table.add_column("IPO", style="cyan", no_wrap=True)
        table.add_column("Type", style="dim", no_wrap=True)
        table.add_column("Status", no_wrap=True)
        table.add_column("Bidding", no_wrap=True)
        table.add_column("Price", justify="right", no_wrap=True)
        table.add_column("Lot", justify="right", no_wrap=True)
        table.add_column("Min Inv.", justify="right", no_wrap=True)
        table.add_column("Issue", justify="right", no_wrap=True)
        table.add_column("GMP (Med)", justify="right", no_wrap=True)
        table.add_column("Est. %", justify="right", no_wrap=True)

        for ipo in ipos:
            gmp_med = ipo.get("gmp_median")
            est = ipo.get("est_listing_gain_pct")
            table.add_row(
                str(ipo.get("name", "-")),
                str(ipo.get("type", "-")),
                str(ipo.get("status", "-")),
                str(ipo.get("bidding", "-")),
                fmt_inr(ipo.get("price_band")) if ipo.get("price_band") is not None else "-",
                str(to_int(ipo.get("lot_size"))) if ipo.get("lot_size") is not None else "-",
                fmt_inr(ipo.get("min_investment")) if ipo.get("min_investment") is not None else "-",
                str(ipo.get("issue_size") or "-"),
                fmt_pnl(gmp_med) if gmp_med is not None else "[dim]-[/dim]",
                fmt_pct(est) if est is not None else "[dim]-[/dim]",
            )
        console.print(table)

    in_sample = data.get("n_ipos_in_sample", len(ipos))
    tracked = data.get("n_ipos_tracked", len(ipos))
    updated = str(data.get("updated_at") or "-")[:16].replace("T", " ")
    sample_note = f"Showing {in_sample} of {tracked} tracked (sample feed)" if data.get("sample") else f"{len(ipos)} IPOs"
    console.print(f"  [dim]{sample_note} | Updated: {updated} | {src}[/dim]")
    console.print("  [dim]Source: gmptoday.in (https://gmptoday.in) | CC-BY-4.0[/dim]")


def cmd_ipo_score(args: list[str] | None = None) -> None:
    _, force = _parse_force(args or [])
    try:
        gmp_data, src = fetch_json_cached(GMPTODAY_GMP_URL, "gmp", force_refresh=force)
    except requests.RequestException as error:
        console.print(f"[red]Could not fetch IPO feed: {type(error).__name__}[/red]")
        return

    over_pct = 57.0
    try:
        acc_data, _ = fetch_json_cached(GMPTODAY_ACCURACY_URL, "accuracy", force_refresh=force)
        over_pct = to_float((acc_data.get("summary") or {}).get("over_pct") or 57.0)
    except requests.RequestException:
        pass

    ipos = gmp_data.get("ipos") or []
    if not ipos:
        console.print("[dim]No IPOs available to score right now.[/dim]")
        return

    scored = []
    for ipo in ipos:
        score, label, notes = _score_ipo(ipo, over_pred_pct=over_pct)
        scored.append((score, label, notes, ipo))
    scored.sort(key=lambda x: x[0], reverse=True)

    console.print(f"[bold cyan]IPOQuant | IPO Conviction Score[/bold cyan] [dim](heuristic, not advice | {src})[/dim]")
    for score, label, notes, ipo in scored:
        render_compact_card(
            f"{ipo.get('name', '-')} ({ipo.get('type', '-')}) — {score}/100 {label}",
            [
                ("Bidding", str(ipo.get("bidding", "-"))),
                ("Min Inv.", fmt_inr(ipo.get("min_investment"))),
                ("GMP Est. Gain", fmt_pct(ipo.get("est_listing_gain_pct"))),
                ("Drivers", "; ".join(notes)),
            ],
        )
    console.print("  [dim]Disclaimer: heuristic rubric on public GMP data only, not financial advice.[/dim]")


def cmd_ipo_perf(args: list[str]) -> None:
    args, force = _parse_force(args)
    try:
        data, src = fetch_json_cached(GMPTODAY_PERF_URL, "performance", force_refresh=force)
    except requests.RequestException as error:
        console.print(f"[red]Could not fetch IPO performance feed: {type(error).__name__}[/red]")
        return

    ipos = data.get("ipos") or []
    if not ipos:
        console.print("[dim]No IPO performance data available.[/dim]")
        return

    query = " ".join(args).strip()
    if query.isdigit():
        limit = max(1, min(int(query), 50))
        filtered = ipos[:limit]
        subtitle = f"Latest {len(filtered)} of {len(ipos)}"
    elif query:
        q = query.lower()
        filtered = [
            x for x in ipos
            if q in str(x.get("symbol", "")).lower() or q in str(x.get("name", "")).lower()
        ][:20]
        subtitle = f"Filter: '{query}' ({len(filtered)} match(es))"
    else:
        filtered = ipos[:10]
        subtitle = f"Latest {len(filtered)} of {len(ipos)}"

    if not filtered:
        console.print(f"[dim]No listed IPOs matched '{query}'.[/dim]")
        return

    summary = data.get("summary") or {}
    if summary and (not query or query.isdigit()):
        console.print(
            f"  [dim]NSE Session:[/dim] {data.get('session', '-')}   "
            f"[dim]Listed:[/dim] {summary.get('n', '-')}   "
            f"[dim]Above Issue:[/dim] {summary.get('above_issue', '-')}   "
            f"[dim]Median vs Issue:[/dim] {fmt_pct(summary.get('median_vs_issue'))}   "
            f"[dim]({src})[/dim]"
        )

    if console.width < 108:
        console.print(f"[bold cyan]IPOQuant | Listed IPO Performance ({subtitle})[/bold cyan]")
        for ipo in filtered:
            withheld = bool(ipo.get("returns_withheld"))
            vs_issue = "[dim]withheld[/dim]" if withheld or ipo.get("vs_issue_pct") is None else fmt_pct(ipo.get("vs_issue_pct"))
            vs_list = "[dim]withheld[/dim]" if withheld or ipo.get("vs_listing_pct") is None else fmt_pct(ipo.get("vs_listing_pct"))
            list_gain = fmt_pct(ipo.get("listing_gain_pct")) if ipo.get("listing_gain_pct") is not None else "[dim]-[/dim]"
            render_compact_card(
                f"{ipo.get('symbol', '-')} — {ipo.get('name', '-')}",
                [
                    ("Type / Listed", f"{ipo.get('type', '-')} | {ipo.get('listed_date', '-')}"),
                    ("Issue Price", fmt_inr(ipo.get("issue_price"))),
                    ("Listing Price", f"{fmt_inr(ipo.get('listing_price'))} ({list_gain})"),
                    ("Last Close", f"{fmt_inr(ipo.get('last_close'))} ({ipo.get('close_date', '-')})"),
                    ("vs Issue", vs_issue),
                    ("vs Listing", vs_list),
                ],
            )
    else:
        table = Table(
            title=f"IPOQuant | Listed IPO Performance ({subtitle})",
            title_style="bold cyan",
            box=box.ROUNDED,
        )
        table.add_column("Symbol", style="cyan", no_wrap=True)
        table.add_column("Listed", style="dim", no_wrap=True)
        table.add_column("Type", style="dim", no_wrap=True)
        table.add_column("Issue", justify="right", no_wrap=True)
        table.add_column("Listing", justify="right", no_wrap=True)
        table.add_column("List %", justify="right", no_wrap=True)
        table.add_column("Close", justify="right", no_wrap=True)
        table.add_column("vs Issue", justify="right", no_wrap=True)
        table.add_column("vs List", justify="right", no_wrap=True)

        for ipo in filtered:
            withheld = bool(ipo.get("returns_withheld"))
            vs_issue = "[dim]withheld[/dim]" if withheld or ipo.get("vs_issue_pct") is None else fmt_pct(ipo.get("vs_issue_pct"))
            vs_list = "[dim]withheld[/dim]" if withheld or ipo.get("vs_listing_pct") is None else fmt_pct(ipo.get("vs_listing_pct"))
            list_gain = fmt_pct(ipo.get("listing_gain_pct")) if ipo.get("listing_gain_pct") is not None else "[dim]-[/dim]"
            table.add_row(
                str(ipo.get("symbol", "-")),
                str(ipo.get("listed_date", "-")),
                str(ipo.get("type", "-")),
                fmt_inr(ipo.get("issue_price")),
                fmt_inr(ipo.get("listing_price")),
                list_gain,
                fmt_inr(ipo.get("last_close")),
                vs_issue,
                vs_list,
            )
        console.print(table)

    console.print("  [dim]Source: gmptoday.in (https://gmptoday.in/ipo-performance/) | CC-BY-4.0[/dim]")


def cmd_ipo_accuracy(args: list[str]) -> None:
    args, force = _parse_force(args)
    try:
        data, src = fetch_json_cached(GMPTODAY_ACCURACY_URL, "accuracy", force_refresh=force)
    except requests.RequestException as error:
        console.print(f"[red]Could not fetch IPO accuracy feed: {type(error).__name__}[/red]")
        return

    rows = data.get("rows") or []
    summary = data.get("summary") or {}
    if not rows:
        console.print("[dim]No GMP accuracy records available.[/dim]")
        return

    query = " ".join(args).strip()
    if query.isdigit():
        limit = max(1, min(int(query), 50))
        filtered = rows[:limit]
        subtitle = f"Latest {len(filtered)} of {len(rows)}"
    elif query:
        q = query.lower()
        filtered = [
            r for r in rows
            if q in str(r.get("name", "")).lower() or q in str(r.get("slug", "")).lower()
        ][:20]
        subtitle = f"Filter: '{query}' ({len(filtered)} match(es))"
    else:
        filtered = rows[:8]
        subtitle = f"Latest {len(filtered)} of {len(rows)}"

    if summary and (not query or query.isdigit()):
        best = summary.get("best") or {}
        worst = summary.get("worst") or {}
        render_compact_card(
            f"GMP Accuracy Summary ({src})",
            [
                ("Period", f"{summary.get('first', '-')} to {summary.get('last', '-')}"),
                ("Scored IPOs", f"{summary.get('n', '-')} ({summary.get('mainboard', '-')} MB / {summary.get('sme', '-')} SME)"),
                ("Pos. GMP -> Green Open", f"{summary.get('pos_pct', '-')}% ({summary.get('pos_up', '-')}/{summary.get('pos_n', '-')})"),
                ("Direction Accuracy", f"{summary.get('call_pct', '-')}%"),
                ("Median Miss", f"{summary.get('median_miss', '-')} pp"),
                ("Within +/-5 pp", f"{summary.get('within_5_pct', '-')}% ({summary.get('within_5', '-')}/{summary.get('n', '-')})"),
                ("Over-predicted", f"{summary.get('over_pct', '-')}%"),
                ("Biggest Beat", f"{best.get('name', '-')} ({fmt_pct(best.get('miss'), ' pp')})" if best else "-"),
                ("Biggest Miss", f"{worst.get('name', '-')} ({fmt_pct(worst.get('miss'), ' pp')})" if worst else "-"),
            ],
        )

    if not filtered:
        console.print(f"[dim]No scored IPOs matched '{query}'.[/dim]")
        return

    if console.width < 108:
        console.print(f"[bold cyan]IPOQuant | GMP vs Actual Listing ({subtitle})[/bold cyan]")
        for r in filtered:
            render_compact_card(
                f"{r.get('name', '-')} ({r.get('type', '-')})",
                [
                    ("Listed", str(r.get("listed", "-"))),
                    ("Issue Price", fmt_inr(r.get("issue"))),
                    ("Pre-list GMP", f"{fmt_pnl(r.get('gmp'))} ({fmt_pct(r.get('gmp_pct'))})"),
                    ("Actual Open", f"{fmt_inr(r.get('open'))} ({fmt_pct(r.get('open_pct'))})"),
                    ("Miss (Open - GMP)", fmt_pct(r.get("miss"), " pp")),
                    ("Trackers / Read", f"{r.get('n', '-')} src | {r.get('read_on', '-')}"),
                ],
            )
    else:
        table = Table(
            title=f"IPOQuant | GMP vs Actual Listing ({subtitle})",
            title_style="bold cyan",
            box=box.ROUNDED,
        )
        table.add_column("IPO", style="cyan", no_wrap=True)
        table.add_column("Type", style="dim", no_wrap=True)
        table.add_column("Listed", style="dim", no_wrap=True)
        table.add_column("Issue", justify="right", no_wrap=True)
        table.add_column("GMP", justify="right", no_wrap=True)
        table.add_column("GMP %", justify="right", no_wrap=True)
        table.add_column("Open", justify="right", no_wrap=True)
        table.add_column("Open %", justify="right", no_wrap=True)
        table.add_column("Miss pp", justify="right", no_wrap=True)

        for r in filtered:
            table.add_row(
                str(r.get("name", "-")),
                str(r.get("type", "-")),
                str(r.get("listed", "-")),
                fmt_inr(r.get("issue")),
                fmt_pnl(r.get("gmp")),
                fmt_pct(r.get("gmp_pct")),
                fmt_inr(r.get("open")),
                fmt_pct(r.get("open_pct")),
                fmt_pct(r.get("miss"), ""),
            )
        console.print(table)

    console.print("  [dim]Source: IPO GMP Today — https://gmptoday.in/accuracy/ | CC BY 4.0[/dim]")


def cmd_ipo_backtest(args: list[str] | None = None) -> None:
    _, force = _parse_force(args or [])
    try:
        perf_data, src = fetch_json_cached(GMPTODAY_PERF_URL, "performance", force_refresh=force)
        acc_data, _ = fetch_json_cached(GMPTODAY_ACCURACY_URL, "accuracy", force_refresh=force)
    except requests.RequestException as error:
        console.print(f"[red]Could not fetch IPO datasets: {type(error).__name__}[/red]")
        return

    perf_ipos = perf_data.get("ipos") or []
    acc_rows = acc_data.get("rows") or []

    # 1. Mainboard vs SME breakdown
    seg_table = Table(
        title=f"IPOQuant | Backtest: Mainboard vs SME ({src})",
        title_style="bold cyan",
        box=box.ROUNDED,
    )
    seg_table.add_column("Segment", style="cyan", no_wrap=True)
    seg_table.add_column("N", justify="right", no_wrap=True)
    seg_table.add_column("Green List", justify="right", no_wrap=True)
    seg_table.add_column("Med. List", justify="right", no_wrap=True)
    seg_table.add_column("Med. Now", justify="right", no_wrap=True)

    for seg in ("Mainboard", "SME", "All"):
        subset = perf_ipos if seg == "All" else [x for x in perf_ipos if str(x.get("type", "")).lower() == seg.lower()]
        list_gains = [to_float(x.get("listing_gain_pct")) for x in subset if x.get("listing_gain_pct") is not None]
        now_gains = [
            to_float(x.get("vs_issue_pct"))
            for x in subset
            if not x.get("returns_withheld") and x.get("vs_issue_pct") is not None
        ]
        green = sum(1 for g in list_gains if g > 0)
        green_pct = f"{green}/{len(list_gains)} ({green / len(list_gains) * 100:.0f}%)" if list_gains else "-"
        med_list = fmt_pct(statistics.median(list_gains)) if list_gains else "-"
        med_now = fmt_pct(statistics.median(now_gains)) if now_gains else "-"
        seg_table.add_row(seg, str(len(subset)), green_pct, med_list, med_now)

    console.print(seg_table)

    # 2. GMP Bucket accuracy breakdown
    buckets = [
        ("<= 0%", lambda g: g <= 0),
        ("0–10%", lambda g: 0 < g <= 10),
        ("10–25%", lambda g: 10 < g <= 25),
        ("> 25%", lambda g: g > 25),
    ]
    b_table = Table(
        title="IPOQuant | Backtest: Actual Open by Pre-List GMP Bucket",
        title_style="bold cyan",
        box=box.ROUNDED,
    )
    b_table.add_column("GMP Bucket", style="cyan", no_wrap=True)
    b_table.add_column("N", justify="right", no_wrap=True)
    b_table.add_column("Green Open", justify="right", no_wrap=True)
    b_table.add_column("Med. GMP", justify="right", no_wrap=True)
    b_table.add_column("Med. Open", justify="right", no_wrap=True)
    b_table.add_column("Med. Miss", justify="right", no_wrap=True)

    for label, pred in buckets:
        subset = [r for r in acc_rows if r.get("gmp_pct") is not None and pred(to_float(r.get("gmp_pct")))]
        if not subset:
            b_table.add_row(label, "0", "-", "-", "-", "-")
            continue
        opens = [to_float(r.get("open_pct")) for r in subset]
        gmps = [to_float(r.get("gmp_pct")) for r in subset]
        misses = [to_float(r.get("miss")) for r in subset]
        green = sum(1 for o in opens if o > 0)
        b_table.add_row(
            label,
            str(len(subset)),
            f"{green / len(subset) * 100:.0f}%",
            fmt_pct(statistics.median(gmps)),
            fmt_pct(statistics.median(opens)),
            fmt_pct(statistics.median(misses), " pp"),
        )

    console.print(b_table)
    console.print(f"  [dim]Session: {perf_data.get('session', '-')} | Scored GMP rows: {len(acc_rows)} | gmptoday.in (CC BY 4.0)[/dim]")


def cmd_calc(args: list[str]) -> None:
    if len(args) < 2:
        console.print(
            "[yellow]Usage:[/yellow] calc <price> <lot_size> [lots=1] [gmp=0]\n"
            "[dim]Example: calc 265 56 1 14[/dim]"
        )
        return

    try:
        price = float(args[0])
        lot_size = int(args[1])
        lots = int(args[2]) if len(args) >= 3 else 1
        gmp = float(args[3]) if len(args) >= 4 else 0.0
    except ValueError:
        console.print("[red]Invalid number. Example: calc 265 56 1 14[/red]")
        return

    if price <= 0 or lot_size <= 0 or lots <= 0:
        console.print("[red]Price, lot size, and lots must all be positive.[/red]")
        return

    shares = lot_size * lots
    investment = price * shares

    if investment <= 200_000:
        category = "Retail (<= Rs.2L)"
    elif investment <= 1_000_000:
        category = "sNII (> Rs.2L to Rs.10L)"
    else:
        category = "bNII (> Rs.10L)"

    rows = [
        ("Issue Price", fmt_inr(price)),
        ("Lot Size x Lots", f"{lot_size} x {lots} = {shares} shares"),
        ("Total Required", f"[bold]{fmt_inr(investment)}[/bold]"),
        ("Category", category),
    ]

    if gmp != 0:
        est_list = price + gmp
        est_profit = gmp * shares
        est_pct = (gmp / price) * 100
        rows.extend([
            ("Assumed GMP", f"{fmt_pnl(gmp)} / share"),
            ("Est. Listing Price", fmt_inr(est_list)),
            ("Est. Listing Profit", f"{fmt_pnl(est_profit)} ({fmt_pct(est_pct)})"),
        ])

    render_compact_card("IPO Application Calculator", rows)


def cmd_allot(args: list[str]) -> None:
    """Usage: allot <subscription_x> [applications=1] [amount_per_app=0]"""
    if not args:
        console.print(
            "[yellow]Usage:[/yellow] allot <subscription_x> [applications=1] [amount_per_app=0]\n"
            "[dim]Example: allot 12.5 3 14840  (12.5x oversubscribed, 3 family PANs, Rs.14,840 each)[/dim]"
        )
        return

    try:
        sub_x = float(args[0])
        apps = int(args[1]) if len(args) >= 2 else 1
        amt_each = float(args[2]) if len(args) >= 3 else 0.0
    except ValueError:
        console.print("[red]Invalid number. Example: allot 12.5 3 14840[/red]")
        return

    if sub_x <= 0 or apps <= 0 or amt_each < 0:
        console.print("[red]Subscription and applications must be positive.[/red]")
        return

    p_one = 1.0 if sub_x <= 1.0 else (1.0 / sub_x)
    p_at_least_one = 1.0 - ((1.0 - p_one) ** apps)
    expected_allots = p_one * apps

    rows = [
        ("Category Sub.", f"{sub_x:.2f}x"),
        ("Unique PAN Apps", str(apps)),
        ("Odds per PAN", f"[bold]{p_one * 100:.2f}%[/bold] (1 in {sub_x:.1f})" if sub_x > 1 else "[green]100.00%[/green]"),
        ("Odds >= 1 Allotment", f"[bold green]{p_at_least_one * 100:.2f}%[/bold green]"),
        ("Expected Allotments", f"{expected_allots:.2f} lot(s)"),
    ]
    if amt_each > 0:
        rows.append(("Capital Blocked", fmt_inr(amt_each * apps)))

    render_compact_card("IPO Allotment Odds (Lottery Model)", rows)
    console.print("  [dim]Assumes equal-lot independent draws across unique PAN applications.[/dim]")


def _export_ics(ipos: list[dict]) -> str | None:
    events = []
    for ipo in ipos:
        open_d = _parse_iso_date(ipo.get("open_date"))
        close_d = _parse_iso_date(ipo.get("close_date"))
        if not open_d:
            continue
        end_d = close_d if close_d else open_d
        # ICS all-day DTEND is exclusive (+1 day)
        from datetime import timedelta
        dtend = end_d + timedelta(days=1)
        slug = re.sub(r"[^a-zA-Z0-9-]", "", str(ipo.get("slug", "ipo")))
        name = str(ipo.get("name", "IPO")).replace(",", "\\,")
        desc = f"{ipo.get('type', '')} IPO | Price: {ipo.get('price_band')} | Lot: {ipo.get('lot_size')} | Min: {ipo.get('min_investment')}"
        events.append("\r\n".join([
            "BEGIN:VEVENT",
            f"UID:{slug}-{open_d.strftime('%Y%m%d')}@ipoquant",
            f"DTSTART;VALUE=DATE:{open_d.strftime('%Y%m%d')}",
            f"DTEND;VALUE=DATE:{dtend.strftime('%Y%m%d')}",
            f"SUMMARY:IPO: {name} ({ipo.get('type', '')})",
            f"DESCRIPTION:{desc}",
            "END:VEVENT",
        ]))
    if not events:
        return None
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out = EXPORTS_DIR / f"ipo_calendar_{datetime.now().strftime('%Y%m%d_%H%M%S')}.ics"
    ics_body = "\r\n".join([
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//IPOQuant//IPO Calendar//EN",
        *events,
        "END:VCALENDAR",
        "",
    ])
    out.write_text(ics_body, encoding="utf-8")
    return str(out)


def cmd_ipo_cal(args: list[str]) -> None:
    args, force = _parse_force(args)
    export_ics = any(a.lower() in {"ics", "--ics", "export"} for a in args)

    try:
        data, src = fetch_json_cached(GMPTODAY_GMP_URL, "gmp", force_refresh=force)
    except requests.RequestException as error:
        console.print(f"[red]Could not fetch IPO feed: {type(error).__name__}[/red]")
        return

    ipos = data.get("ipos") or []
    if not ipos:
        console.print("[dim]No upcoming/open IPO dates available.[/dim]")
        return

    today = date.today()
    table = Table(title=f"IPOQuant | IPO Calendar ({src})", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("IPO", style="cyan")
    table.add_column("Type", style="dim", no_wrap=True)
    table.add_column("Dates", no_wrap=True)
    table.add_column("Countdown", justify="right", no_wrap=True)

    for ipo in ipos:
        open_d = _parse_iso_date(ipo.get("open_date"))
        close_d = _parse_iso_date(ipo.get("close_date"))
        if open_d and today < open_d:
            days = (open_d - today).days
            countdown = f"[yellow]Opens in {days}d[/yellow]"
        elif open_d and close_d and open_d <= today <= close_d:
            left = (close_d - today).days
            countdown = f"[green]OPEN ({left}d left)[/green]"
        elif close_d and today > close_d:
            countdown = "[dim]Closed[/dim]"
        else:
            countdown = str(ipo.get("status", "-"))
        table.add_row(str(ipo.get("name", "-")), str(ipo.get("type", "-")), str(ipo.get("bidding", "-")), countdown)

    console.print(table)
    if export_ics:
        saved = _export_ics(ipos)
        if saved:
            console.print(f"[green]Exported calendar (.ics) to:[/green] {saved}")
        else:
            console.print("[dim]No dated events available to export.[/dim]")
    else:
        console.print("  [dim]Tip: run 'ipo-cal ics' to export .ics for Google/Outlook Calendar.[/dim]")


def cmd_portfolio_ipo(kite) -> None:
    holdings = kite.holdings()
    if not holdings:
        console.print("[dim]No holdings found to match against IPO data.[/dim]")
        return

    try:
        perf_data, _ = fetch_json_cached(GMPTODAY_PERF_URL, "performance")
        perf_by_sym = {str(x.get("symbol", "")).upper(): x for x in (perf_data.get("ipos") or [])}
    except requests.RequestException as error:
        console.print(f"[red]Could not fetch IPO performance feed: {type(error).__name__}[/red]")
        return

    acc_by_slug = {}
    try:
        acc_data, _ = fetch_json_cached(GMPTODAY_ACCURACY_URL, "accuracy")
        acc_by_slug = {str(r.get("slug", "")).lower(): r for r in (acc_data.get("rows") or [])}
    except requests.RequestException:
        pass

    matched = 0
    for h in sorted(holdings, key=lambda x: x.get("tradingsymbol", "")):
        sym = str(h.get("tradingsymbol", "")).upper()
        perf = perf_by_sym.get(sym)
        if not perf:
            continue
        matched += 1
        qty = to_int(h.get("quantity")) + to_int(h.get("t1_quantity"))
        avg = to_float(h.get("average_price"))
        ltp = to_float(h.get("last_price"))
        issue = to_float(perf.get("issue_price"))
        listing = to_float(perf.get("listing_price"))
        list_pct = to_float(perf.get("listing_gain_pct"))
        vs_issue = ((ltp - issue) / issue * 100) if issue > 0 else 0.0
        vs_listing = ((ltp - listing) / listing * 100) if listing > 0 else 0.0
        holding_pnl = to_float(h.get("pnl")) if h.get("pnl") is not None else (ltp - avg) * qty

        rows = [
            ("Listed / Type", f"{perf.get('listed_date', '-')} | {perf.get('type', '-')}"),
            ("Your Holding", f"{qty} @ {fmt_inr(avg)} (LTP {fmt_inr(ltp)})"),
            ("Your P&L", fmt_pnl(holding_pnl)),
            ("Issue -> Listing", f"{fmt_inr(issue)} -> {fmt_inr(listing)} ({fmt_pct(list_pct)})"),
            ("LTP vs Issue / List", f"{fmt_pct(vs_issue)} / {fmt_pct(vs_listing)}"),
        ]
        acc = acc_by_slug.get(str(perf.get("slug", "")).lower())
        if acc:
            rows.append(("Pre-list GMP", f"{fmt_pnl(acc.get('gmp'))} ({fmt_pct(acc.get('gmp_pct'))})"))
        render_compact_card(f"{sym} — {perf.get('name', sym)}", rows)

    if matched == 0:
        console.print("[dim]None of your current holdings matched the 12-month NSE IPO dataset.[/dim]")
    else:
        console.print("  [dim]Source: gmptoday.in (https://gmptoday.in) | CC-BY-4.0[/dim]")
