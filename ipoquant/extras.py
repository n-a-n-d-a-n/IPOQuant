import html
import statistics
import subprocess
import sys
import webbrowser
from datetime import datetime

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
from .formatting import console, fmt_inr, to_float, to_int
from .journal import _load_journal

REGISTRARS = [
    ("MUFG Intime (Link Intime)", "https://in.mpms.mufg.com/Initial_Offer/public-issues.html"),
    ("KFinTech", "https://kosmic.kfintech.com/ipostatus/"),
    ("Bigshare Services", "https://ipo.bigshareonline.com/ipo_status.html"),
    ("Purva Sharegistry", "https://www.purvashare.com/investor-service/ipo-query"),
    ("Skyline Financial", "https://www.skylinerta.com/ipo.php"),
    ("Maashitla Securities", "https://maashitla.com/allotment-status/public-issues"),
    ("Cameo Corporate", "https://ipo.cameoindia.com/"),
    ("BSE Allotment Status", "https://www.bseindia.com/investors/appli_check.aspx"),
    ("NSE IPO Bid Status", "https://www.nseindia.com/invest/check-trades-bids-verify-ipo-bids"),
]


def send_windows_toast(title: str, message: str) -> bool:
    """Best-effort native Windows toast notification (no extra dependencies)."""
    if sys.platform != "win32":
        return False
    safe_title = title.replace("'", "''")
    safe_msg = message.replace("'", "''")
    ps_script = (
        "[Windows.UI.Notifications.ToastNotificationManager, Windows.UI.Notifications, ContentType = WindowsRuntime] > $null;"
        "$template = [Windows.UI.Notifications.ToastNotificationManager]::GetTemplateContent([Windows.UI.Notifications.ToastTemplateType]::ToastText02);"
        "$nodes = $template.GetElementsByTagName('text');"
        f"$nodes.Item(0).AppendChild($template.CreateTextNode('{safe_title}')) > $null;"
        f"$nodes.Item(1).AppendChild($template.CreateTextNode('{safe_msg}')) > $null;"
        "$toast = [Windows.UI.Notifications.ToastNotification]::new($template);"
        "$notifier = [Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier('IPOQuant');"
        "$notifier.Show($toast);"
    )
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", ps_script],
            capture_output=True,
            timeout=6,
            check=False,
        )
        return proc.returncode == 0
    except Exception:
        return False


def cmd_registrar(args: list[str]) -> None:
    query = " ".join(args).strip().lower()
    rows = [r for r in REGISTRARS if not query or query in r[0].lower() or query in r[1].lower()]
    if not rows:
        console.print(f"[dim]No registrar matched '{query}'. Showing all:[/dim]")
        rows = REGISTRARS

    table = Table(title="IPOQuant | Official IPO Allotment Portals", title_style="bold cyan", box=box.ROUNDED)
    table.add_column("Registrar / Exchange", style="cyan", no_wrap=True)
    table.add_column("Allotment Check URL")
    for name, url in rows:
        table.add_row(name, url)
    console.print(table)
    console.print("  [dim]Keep your PAN or Application Number handy to verify allotment status.[/dim]")


def _svg_bar_chart(title: str, bars: list[tuple[str, float, str]]) -> str:
    if not bars:
        return ""
    width = 440
    height = 38 * len(bars) + 28
    max_val = max(max(abs(v) for _, v, _ in bars), 1.0)
    lines = [
        f'<svg viewBox="0 0 {width} {height}" width="100%" style="max-width:{width}px">',
        f'<text x="0" y="16" fill="#94a3b8" font-size="12" font-family="system-ui,sans-serif">{html.escape(title)}</text>',
    ]
    for i, (label, val, color) in enumerate(bars):
        y = 32 + i * 38
        bar_w = max(2, int((abs(val) / max_val) * 230))
        lines.append(
            f'<text x="0" y="{y + 15}" fill="#e2e8f0" font-size="12" font-family="system-ui,sans-serif">{html.escape(label)}</text>'
            f'<rect x="115" y="{y}" width="{bar_w}" height="20" rx="4" fill="{color}" />'
            f'<text x="{122 + bar_w}" y="{y + 15}" fill="#cbd5e1" font-size="12" font-family="system-ui,sans-serif">{val:+.1f}%</text>'
        )
    lines.append("</svg>")
    return "\n".join(lines)


def build_html_report(session, cache_ttl: int = 600) -> str:
    """Generate a self-contained dark-mode HTML dashboard and return its file path."""
    gmp_data = perf_data = acc_data = {}
    try:
        gmp_data, _ = fetch_json_cached(GMPTODAY_GMP_URL, "gmp", ttl=cache_ttl)
        perf_data, _ = fetch_json_cached(GMPTODAY_PERF_URL, "performance", ttl=cache_ttl)
        acc_data, _ = fetch_json_cached(GMPTODAY_ACCURACY_URL, "accuracy", ttl=cache_ttl)
    except requests.RequestException:
        pass

    holdings = []
    if session and session.is_authenticated:
        try:
            holdings = session.kite.holdings()
        except Exception:
            holdings = []

    journal = _load_journal()
    ipos = gmp_data.get("ipos") or []
    perf_ipos = perf_data.get("ipos") or []
    acc_rows = acc_data.get("rows") or []
    acc_sum = acc_data.get("summary") or {}

    holdings_val = sum(
        to_float(h.get("last_price")) * (to_int(h.get("quantity")) + to_int(h.get("t1_quantity")))
        for h in holdings
    )
    holdings_pnl = sum(to_float(h.get("pnl")) for h in holdings)

    # Segment chart data
    seg_bars = []
    for seg, color in (("Mainboard", "#22d3ee"), ("SME", "#f59e0b")):
        sub = [x for x in perf_ipos if str(x.get("type", "")).lower() == seg.lower() and not x.get("returns_withheld") and x.get("vs_issue_pct") is not None]
        if sub:
            med = statistics.median([to_float(x["vs_issue_pct"]) for x in sub])
            seg_bars.append((seg, med, "#22c55e" if med >= 0 else "#ef4444"))

    # GMP bucket chart data
    bucket_bars = []
    for label, pred in (
        ("<= 0% GMP", lambda g: g <= 0),
        ("0-10% GMP", lambda g: 0 < g <= 10),
        ("10-25% GMP", lambda g: 10 < g <= 25),
        ("> 25% GMP", lambda g: g > 25),
    ):
        sub = [r for r in acc_rows if r.get("gmp_pct") is not None and pred(to_float(r.get("gmp_pct")))]
        if sub:
            med_open = statistics.median([to_float(r.get("open_pct")) for r in sub])
            bucket_bars.append((label, med_open, "#22c55e" if med_open >= 0 else "#ef4444"))

    def _tr(cells: list[str]) -> str:
        return "<tr>" + "".join(f"<td>{html.escape(str(c))}</td>" for c in cells) + "</tr>"

    upcoming_rows = "\n".join(
        _tr([
            i.get("name", "-"),
            i.get("type", "-"),
            i.get("bidding", "-"),
            fmt_inr(i.get("price_band")) if i.get("price_band") is not None else "-",
            fmt_inr(i.get("min_investment")) if i.get("min_investment") is not None else "-",
            f"{to_float(i.get('est_listing_gain_pct')):+.1f}%" if i.get("est_listing_gain_pct") is not None else "-",
        ])
        for i in ipos
    ) or '<tr><td colspan="6">No upcoming IPO data cached.</td></tr>'

    recent_rows = "\n".join(
        _tr([
            p.get("symbol", "-"),
            p.get("listed_date", "-"),
            p.get("type", "-"),
            fmt_inr(p.get("issue_price")),
            fmt_inr(p.get("last_close")),
            "withheld" if p.get("returns_withheld") else f"{to_float(p.get('vs_issue_pct')):+.2f}%",
        ])
        for p in perf_ipos[:12]
    ) or '<tr><td colspan="6">No listed IPO data cached.</td></tr>'

    holding_rows = "\n".join(
        _tr([
            h.get("tradingsymbol", "-"),
            str(to_int(h.get("quantity")) + to_int(h.get("t1_quantity"))),
            fmt_inr(h.get("average_price")),
            fmt_inr(h.get("last_price")),
            fmt_inr(h.get("pnl"), signed=True),
        ])
        for h in holdings
    ) or '<tr><td colspan="5">Not logged in or no holdings.</td></tr>'

    stamp = datetime.now().strftime("%Y-%m-%d %H:%M IST")
    doc = f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width,initial-scale=1" />
<title>IPOQuant Report — {stamp}</title>
<style>
  body {{ margin:0; padding:24px; background:#0f172a; color:#e2e8f0; font-family:system-ui,-apple-system,sans-serif; }}
  .wrap {{ max-width:1040px; margin:0 auto; }}
  h1 {{ margin:0 0 4px; color:#38bdf8; font-size:24px; }}
  .sub {{ color:#94a3b8; font-size:13px; margin-bottom:20px; }}
  .grid {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(180px,1fr)); gap:12px; margin-bottom:20px; }}
  .card {{ background:#1e293b; border:1px solid #334155; border-radius:10px; padding:14px 16px; }}
  .k {{ font-size:12px; color:#94a3b8; }}
  .v {{ font-size:20px; font-weight:700; margin-top:4px; }}
  .charts {{ display:grid; grid-template-columns:repeat(auto-fit,minmax(320px,1fr)); gap:12px; margin-bottom:20px; }}
  table {{ width:100%; border-collapse:collapse; font-size:13px; }}
  th, td {{ text-align:left; padding:8px 10px; border-bottom:1px solid #334155; }}
  th {{ color:#38bdf8; font-weight:600; }}
  .section {{ margin-bottom:20px; }}
  .foot {{ color:#64748b; font-size:12px; margin-top:20px; }}
</style>
</head>
<body>
<div class="wrap">
  <h1>IPOQuant v2.0 — Market &amp; Portfolio Report</h1>
  <div class="sub">Generated {stamp} &bull; Read-only snapshot &bull; Public IPO data: gmptoday.in (CC BY 4.0)</div>

  <div class="grid">
    <div class="card"><div class="k">Holdings Value</div><div class="v">{fmt_inr(holdings_val)}</div></div>
    <div class="card"><div class="k">Holdings P&amp;L</div><div class="v">{fmt_inr(holdings_pnl, signed=True)}</div></div>
    <div class="card"><div class="k">Listed IPOs Tracked</div><div class="v">{len(perf_ipos)}</div></div>
    <div class="card"><div class="k">GMP Direction Acc.</div><div class="v">{html.escape(str(acc_sum.get('call_pct', '-')))}%</div></div>
    <div class="card"><div class="k">Journal Entries</div><div class="v">{len(journal)}</div></div>
  </div>

  <div class="charts">
    <div class="card">{_svg_bar_chart("Median Return vs Issue (Mainboard vs SME)", seg_bars)}</div>
    <div class="card">{_svg_bar_chart("Median Actual Open by GMP Bucket", bucket_bars)}</div>
  </div>

  <div class="card section">
    <h3 style="margin-top:0;color:#38bdf8">Your Holdings</h3>
    <table><thead><tr><th>Symbol</th><th>Qty</th><th>Avg</th><th>LTP</th><th>P&amp;L</th></tr></thead><tbody>{holding_rows}</tbody></table>
  </div>

  <div class="card section">
    <h3 style="margin-top:0;color:#38bdf8">Upcoming &amp; Open IPOs</h3>
    <table><thead><tr><th>IPO</th><th>Type</th><th>Dates</th><th>Price</th><th>Min Inv.</th><th>GMP Est.</th></tr></thead><tbody>{upcoming_rows}</tbody></table>
  </div>

  <div class="card section">
    <h3 style="margin-top:0;color:#38bdf8">Latest Listed IPOs (NSE)</h3>
    <table><thead><tr><th>Symbol</th><th>Listed</th><th>Type</th><th>Issue</th><th>Close</th><th>vs Issue</th></tr></thead><tbody>{recent_rows}</tbody></table>
  </div>

  <div class="foot">Informational only — not financial advice. Data attribution: gmptoday.in (CC BY 4.0).</div>
</div>
</body>
</html>"""

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out = EXPORTS_DIR / f"ipoquant_report_{datetime.now().strftime('%Y%m%d_%H%M%S')}.html"
    out.write_text(doc, encoding="utf-8")
    return str(out)


def cmd_report(session, args: list[str]) -> None:
    open_browser = any(a.lower() in {"--open", "open"} for a in args)
    out_path = build_html_report(session)
    console.print(f"[green]HTML report saved to:[/green] {out_path}")
    if open_browser:
        webbrowser.open(f"file:///{out_path.replace(chr(92), '/')}")
    else:
        console.print("  [dim]Tip: run 'report --open' to open it directly in your browser.[/dim]")


def send_webhook_notification(title: str, message: str) -> list[str]:
    """Send optional Telegram and/or Discord webhook notification using .env credentials.

    Returns list of channels successfully notified.
    """
    import os

    sent: list[str] = []
    text = f"{title}\n{message}"

    tg_token = os.getenv("TELEGRAM_BOT_TOKEN", "").strip()
    tg_chat = os.getenv("TELEGRAM_CHAT_ID", "").strip()
    if tg_token and tg_chat:
        try:
            r = requests.post(
                f"https://api.telegram.org/bot{tg_token}/sendMessage",
                json={"chat_id": tg_chat, "text": text},
                timeout=8,
            )
            if r.ok:
                sent.append("telegram")
        except requests.RequestException:
            pass

    discord_url = os.getenv("DISCORD_WEBHOOK_URL", "").strip()
    if discord_url:
        try:
            r = requests.post(discord_url, json={"content": text}, timeout=8)
            if r.ok:
                sent.append("discord")
        except requests.RequestException:
            pass

    return sent


def cmd_notify(args: list[str]) -> None:
    import os

    has_tg = bool(os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID"))
    has_dc = bool(os.getenv("DISCORD_WEBHOOK_URL"))
    if not has_tg and not has_dc:
        console.print(
            "[yellow]No Telegram or Discord webhook configured in .env.[/yellow]\n"
            "[dim]Optional keys to add to C:\\Users\\kabra\\IPOQuant\\.env:\n"
            "  TELEGRAM_BOT_TOKEN=...   and   TELEGRAM_CHAT_ID=...\n"
            "  DISCORD_WEBHOOK_URL=...[/dim]"
        )
        return

    msg = " ".join(args).strip() or "Test notification from IPOQuant v2.0"
    sent = send_webhook_notification("IPOQuant Alert", msg)
    if sent:
        console.print(f"[green]Sent notification via:[/green] {', '.join(sent)}")
    else:
        console.print("[red]Webhook configured, but sending failed. Check token/URL and network.[/red]")
