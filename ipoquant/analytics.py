import csv
from collections import defaultdict, deque
from datetime import datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
from rich import box
from rich.table import Table

from .formatting import console, fmt_inr, fmt_pct, fmt_pnl, normalize_symbol, render_compact_card, to_float
from .kite_free import _run_kite_json


def compute_indicators(candles: list, is_intraday: bool = False) -> dict:
    """Compute technical indicators from OHLCV candle arrays [ts, O, H, L, C, V]."""
    df = pd.DataFrame(candles, columns=["ts", "open", "high", "low", "close", "volume"])
    for col in ("open", "high", "low", "close", "volume"):
        df[col] = pd.to_numeric(df[col], errors="coerce")
    df = df.dropna(subset=["close"])

    close = df["close"]
    high = df["high"]
    low = df["low"]
    vol = df["volume"].fillna(0)
    last_close = float(close.iloc[-1])

    def _sma(n: int) -> float | None:
        return float(close.rolling(n).mean().iloc[-1]) if len(df) >= n else None

    def _ema(n: int) -> float | None:
        return float(close.ewm(span=n, adjust=False).mean().iloc[-1]) if len(df) >= n else None

    # RSI(14) Wilder-style EMA
    rsi_val: float | None = None
    if len(df) >= 15:
        delta = close.diff()
        gain = delta.clip(lower=0).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        loss = (-delta.clip(upper=0)).ewm(alpha=1 / 14, min_periods=14, adjust=False).mean()
        last_gain = float(gain.iloc[-1])
        last_loss = float(loss.iloc[-1])
        if last_loss == 0:
            rsi_val = 100.0 if last_gain > 0 else 50.0
        else:
            rs = last_gain / last_loss
            rsi_val = 100.0 - (100.0 / (1.0 + rs))

    # MACD(12, 26, 9)
    macd_line = macd_sig = macd_hist = None
    if len(df) >= 26:
        ema12 = close.ewm(span=12, adjust=False).mean()
        ema26 = close.ewm(span=26, adjust=False).mean()
        macd_s = ema12 - ema26
        sig_s = macd_s.ewm(span=9, adjust=False).mean()
        macd_line = float(macd_s.iloc[-1])
        macd_sig = float(sig_s.iloc[-1])
        macd_hist = macd_line - macd_sig

    # Bollinger Bands(20, 2)
    bb_mid = bb_up = bb_lo = None
    if len(df) >= 20:
        mid = close.rolling(20).mean()
        std = close.rolling(20).std(ddof=0)
        bb_mid = float(mid.iloc[-1])
        bb_up = float((mid + 2 * std).iloc[-1])
        bb_lo = float((mid - 2 * std).iloc[-1])

    # ATR(14)
    atr_val: float | None = None
    if len(df) >= 15:
        prev_c = close.shift(1)
        tr = pd.concat([
            (high - low),
            (high - prev_c).abs(),
            (low - prev_c).abs(),
        ], axis=1).max(axis=1)
        atr_val = float(tr.ewm(alpha=1 / 14, min_periods=14, adjust=False).mean().iloc[-1])

    # VWAP (best for intraday)
    vwap_val: float | None = None
    if is_intraday and float(vol.sum()) > 0:
        typical = (high + low + close) / 3.0
        vwap_val = float((typical * vol).sum() / vol.sum())

    # Simple descriptive bias label
    signals: list[str] = []
    if rsi_val is not None:
        if rsi_val >= 70:
            signals.append("RSI overbought")
        elif rsi_val <= 30:
            signals.append("RSI oversold")
        else:
            signals.append("RSI neutral")
    if macd_hist is not None:
        signals.append("MACD bullish" if macd_hist > 0 else "MACD bearish")
    sma20 = _sma(20)
    if sma20 is not None:
        signals.append("Above SMA20" if last_close > sma20 else "Below SMA20")
    if vwap_val is not None:
        signals.append("Above VWAP" if last_close > vwap_val else "Below VWAP")

    return {
        "bars": len(df),
        "last_close": last_close,
        "period_high": float(np.nanmax(high.to_numpy())),
        "period_low": float(np.nanmin(low.to_numpy())),
        "sma20": sma20,
        "sma50": _sma(50),
        "sma200": _sma(200),
        "ema12": _ema(12),
        "ema26": _ema(26),
        "rsi14": rsi_val,
        "macd": macd_line,
        "macd_signal": macd_sig,
        "macd_hist": macd_hist,
        "bb_upper": bb_up,
        "bb_mid": bb_mid,
        "bb_lower": bb_lo,
        "atr14": atr_val,
        "vwap": vwap_val,
        "signals": signals,
    }


def cmd_ta(args: list[str]) -> None:
    """Usage: ta <SYMBOL> [interval=day] [days=180]"""
    if not args:
        console.print(
            "[yellow]Usage:[/yellow] ta <SYMBOL> [interval=day] [days=180]\n"
            "[dim]Example: ta CARLINDIA 5minute 2  |  ta INFY day 180[/dim]"
        )
        return

    sym = normalize_symbol(args[0])
    interval = args[1].lower() if len(args) >= 2 else "day"
    is_intraday = interval != "day"
    try:
        days = int(args[2]) if len(args) >= 3 else (2 if is_intraday else 180)
    except ValueError:
        console.print("[red]Invalid days count.[/red]")
        return
    days = max(1, min(days, 365))

    resolved = _run_kite_json(["market", "resolve", sym])
    if not isinstance(resolved, dict) or not (resolved.get("matches") or []):
        console.print(f"[dim]Could not resolve '{sym}'.[/dim]")
        return

    token = resolved["matches"][0].get("instrument_token")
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
            f"[dim]Only {len(candles)} '{interval}' bar(s) found for {sym}. "
            "For newly listed IPOs, try: ta CARLINDIA 5minute 2[/dim]"
        )
        return

    ind = compute_indicators(candles, is_intraday=is_intraday)

    def _opt_inr(val: float | None) -> str:
        return fmt_inr(val) if val is not None else "[dim]n/a[/dim]"

    rows = [
        ("Last Close", f"[bold]{fmt_inr(ind['last_close'])}[/bold]"),
        ("Period Range", f"{fmt_inr(ind['period_low'])} – {fmt_inr(ind['period_high'])}"),
        ("SMA 20 / 50 / 200", f"{_opt_inr(ind['sma20'])} / {_opt_inr(ind['sma50'])} / {_opt_inr(ind['sma200'])}"),
        ("EMA 12 / 26", f"{_opt_inr(ind['ema12'])} / {_opt_inr(ind['ema26'])}"),
        ("RSI (14)", f"{ind['rsi14']:.2f}" if ind["rsi14"] is not None else "[dim]n/a[/dim]"),
        (
            "MACD (12,26,9)",
            f"{ind['macd']:+.2f} / sig {ind['macd_signal']:+.2f} (hist {ind['macd_hist']:+.2f})"
            if ind["macd"] is not None
            else "[dim]n/a[/dim]",
        ),
        (
            "Bollinger (20,2)",
            f"{fmt_inr(ind['bb_lower'])} | {fmt_inr(ind['bb_mid'])} | {fmt_inr(ind['bb_upper'])}"
            if ind["bb_mid"] is not None
            else "[dim]n/a[/dim]",
        ),
        ("ATR (14)", _opt_inr(ind["atr14"])),
    ]
    if ind["vwap"] is not None:
        rows.append(("VWAP (period)", fmt_inr(ind["vwap"])))
    if ind["signals"]:
        rows.append(("Summary", " • ".join(ind["signals"])))

    render_compact_card(f"Technical Indicators | {sym} ({interval}, {ind['bars']} bars)", rows)
    console.print("  [dim]Informational only — not financial advice.[/dim]")


def _parse_date_flex(value: str) -> datetime | None:
    text = str(value or "").strip()[:10]
    for fmt in ("%Y-%m-%d", "%d-%m-%Y", "%d/%m/%Y", "%Y/%m/%d"):
        try:
            return datetime.strptime(text, fmt)
        except ValueError:
            pass
    return None


def analyze_tradebook_rows(rows: list[dict]) -> dict:
    """FIFO realized P&L + STCG/LTCG analysis for Zerodha Console tradebook rows."""
    parsed = []
    for r in rows:
        norm = {str(k).strip().lower(): v for k, v in r.items() if k is not None}
        sym = str(norm.get("symbol") or norm.get("tradingsymbol") or "").strip().upper()
        side = str(norm.get("trade_type") or norm.get("transaction_type") or norm.get("type") or "").strip().lower()
        qty = to_float(norm.get("quantity") or norm.get("qty"))
        price = to_float(norm.get("price") or norm.get("average_price"))
        dt = _parse_date_flex(norm.get("trade_date") or norm.get("order_execution_time") or norm.get("date") or "")
        if not sym or side not in {"buy", "sell"} or qty <= 0 or price <= 0 or dt is None:
            continue
        parsed.append((dt, sym, side, qty, price))

    parsed.sort(key=lambda x: (x[0], 0 if x[2] == "buy" else 1))

    buy_queues: dict[str, deque] = defaultdict(deque)
    symbol_pnl: dict[str, float] = defaultdict(float)
    stcg_pnl = 0.0
    ltcg_pnl = 0.0
    buy_turnover = 0.0
    sell_turnover = 0.0
    matched_trades = 0
    wins = 0

    for dt, sym, side, qty, price in parsed:
        if side == "buy":
            buy_turnover += qty * price
            buy_queues[sym].append([qty, price, dt])
        else:
            sell_turnover += qty * price
            rem = qty
            while rem > 0 and buy_queues[sym]:
                b_qty, b_price, b_dt = buy_queues[sym][0]
                take = min(rem, b_qty)
                pnl = (price - b_price) * take
                holding_days = (dt - b_dt).days
                symbol_pnl[sym] += pnl
                if holding_days >= 365:
                    ltcg_pnl += pnl
                else:
                    stcg_pnl += pnl
                matched_trades += 1
                if pnl > 0:
                    wins += 1
                rem -= take
                if take >= b_qty - 1e-9:
                    buy_queues[sym].popleft()
                else:
                    buy_queues[sym][0][0] = b_qty - take

    ranked = sorted(symbol_pnl.items(), key=lambda x: x[1], reverse=True)
    return {
        "total_rows": len(parsed),
        "matched_lots": matched_trades,
        "wins": wins,
        "win_rate": (wins / matched_trades * 100) if matched_trades > 0 else 0.0,
        "buy_turnover": buy_turnover,
        "sell_turnover": sell_turnover,
        "total_turnover": buy_turnover + sell_turnover,
        "stcg_pnl": stcg_pnl,
        "ltcg_pnl": ltcg_pnl,
        "realized_pnl": stcg_pnl + ltcg_pnl,
        "top_winners": [x for x in ranked if x[1] > 0][:5],
        "top_losers": [x for x in reversed(ranked) if x[1] < 0][:5],
    }


def cmd_tradebook(args: list[str]) -> None:
    if not args:
        console.print(
            "[yellow]Usage:[/yellow] tradebook <path/to/tradebook.csv>\n"
            "[dim]Export CSV from Zerodha Console -> Reports -> Tradebook.[/dim]"
        )
        return

    path = Path(" ".join(args).strip('"')).expanduser()
    if not path.exists():
        console.print(f"[red]File not found:[/red] {path}")
        return

    try:
        with path.open("r", encoding="utf-8-sig", newline="") as f:
            rows = list(csv.DictReader(f))
    except Exception as error:
        console.print(f"[red]Could not read CSV: {type(error).__name__}[/red]")
        return

    res = analyze_tradebook_rows(rows)
    if res["total_rows"] == 0:
        console.print("[yellow]No valid trade rows found. Check CSV headers (symbol, trade_type, quantity, price, trade_date).[/yellow]")
        return

    render_compact_card(
        f"Tradebook FIFO Summary | {path.name}",
        [
            ("Valid Trades", str(res["total_rows"])),
            ("Matched Sell Legs", str(res["matched_lots"])),
            ("Win Rate", f"{res['win_rate']:.1f}% ({res['wins']}/{res['matched_lots']})"),
            ("Buy / Sell Turnover", f"{fmt_inr(res['buy_turnover'])} / {fmt_inr(res['sell_turnover'])}"),
            ("Realized STCG (<1y)", fmt_pnl(res["stcg_pnl"])),
            ("Realized LTCG (>=1y)", fmt_pnl(res["ltcg_pnl"])),
            ("Total Realized P&L", f"[bold]{fmt_pnl(res['realized_pnl'])}[/bold]"),
        ],
    )

    if res["top_winners"] or res["top_losers"]:
        t = Table(title="Realized P&L by Symbol (Top Movers)", title_style="bold cyan", box=box.ROUNDED)
        t.add_column("Symbol", style="cyan", no_wrap=True)
        t.add_column("Realized P&L", justify="right", no_wrap=True)
        for sym, pnl in res["top_winners"] + res["top_losers"]:
            t.add_row(sym, fmt_pnl(pnl))
        console.print(t)
    console.print("  [dim]FIFO estimate before charges/taxes; ignores pre-file opening lots.[/dim]")
