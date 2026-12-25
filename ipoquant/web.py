import json
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer

from .extras import build_html_report
from .formatting import console, to_float, to_int
from .journal import _load_journal


def _make_handler(session):
    class DashboardHandler(BaseHTTPRequestHandler):
        def do_GET(self):
            if self.path == "/api/status":
                holdings_count = 0
                holdings_val = 0.0
                if session and session.is_authenticated:
                    try:
                        hs = session.kite.holdings()
                        holdings_count = len(hs)
                        holdings_val = sum(
                            to_float(h.get("last_price")) * (to_int(h.get("quantity")) + to_int(h.get("t1_quantity")))
                            for h in hs
                        )
                    except Exception:
                        pass
                payload = json.dumps({
                    "app": "IPOQuant v2.0",
                    "authenticated": bool(session and session.is_authenticated),
                    "holdings_count": holdings_count,
                    "holdings_value": round(holdings_val, 2),
                    "journal_entries": len(_load_journal()),
                }).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(payload)
                return

            if self.path in {"/", "/index.html"}:
                from pathlib import Path
                report_path = build_html_report(session, cache_ttl=1800)
                html_text = Path(report_path).read_text(encoding="utf-8")
                Path(report_path).unlink(missing_ok=True)
                html_text = html_text.replace(
                    '<meta name="viewport"',
                    '<meta http-equiv="refresh" content="60" />\n<meta name="viewport"',
                )
                body = html_text.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                try:
                    self.wfile.write(body)
                except (BrokenPipeError, ConnectionAbortedError, ConnectionResetError):
                    pass
                return

            self.send_error(404)

        def log_message(self, format, *args):
            pass

    return DashboardHandler


def cmd_web(session, args: list[str]) -> None:
    port = 8080
    open_browser = False
    for tok in args:
        if tok.lower() in {"--open", "open"}:
            open_browser = True
        elif tok.isdigit():
            port = max(1024, min(int(tok), 65535))

    url = f"http://127.0.0.1:{port}/"
    try:
        server = HTTPServer(("127.0.0.1", port), _make_handler(session))
    except OSError as err:
        console.print(f"[red]Could not start web server on port {port}:[/red] {err}")
        return

    console.print(f"[bold cyan]IPOQuant Local Web Dashboard:[/bold cyan] {url}")
    console.print("[dim]Endpoints: / (auto-refresh 60s)  |  /api/status (JSON)  |  Press Ctrl+C to stop[/dim]")
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        console.print("\n[dim]Stopped web dashboard.[/dim]")
    finally:
        server.server_close()
