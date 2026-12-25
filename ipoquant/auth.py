import os
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlparse

from dotenv import load_dotenv
from kiteconnect import KiteConnect
from kiteconnect.exceptions import TokenException

from .config import ENV_FILE, TOKEN_FILE
from .formatting import console


class _AuthHandler(BaseHTTPRequestHandler):
    def do_GET(self):
        parsed = urlparse(self.path)
        params = parse_qs(parsed.query)

        if parsed.path != "/":
            self.send_error(404)
            return

        token = params.get("request_token", [None])[0]
        if token and params.get("status") == ["success"]:
            self.server.request_token = token
            message = "Login received. Return to PowerShell."
        else:
            message = "Authentication incomplete. Retry login."

        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(message.encode())

    def log_message(self, format, *args):
        pass


class KiteSession:
    def __init__(self) -> None:
        load_dotenv(ENV_FILE)
        self.api_key = os.getenv("KITE_API_KEY")
        self.api_secret = os.getenv("KITE_API_SECRET")
        if not self.api_key or not self.api_secret:
            raise SystemExit("Missing API credentials in .env (KITE_API_KEY / KITE_API_SECRET).")

        self.kite = KiteConnect(api_key=self.api_key)
        self.is_authenticated = False

    def save_token(self, token: str) -> None:
        TOKEN_FILE.write_text(token.strip(), encoding="utf-8")

    def clear_saved_token(self) -> None:
        if TOKEN_FILE.exists():
            TOKEN_FILE.unlink()

    def invalidate_local(self) -> None:
        self.kite.set_access_token("")
        self.clear_saved_token()
        self.is_authenticated = False

    def try_reuse_token(self) -> bool:
        if not TOKEN_FILE.exists():
            return False

        saved = TOKEN_FILE.read_text(encoding="utf-8").strip()
        if not saved:
            self.clear_saved_token()
            return False

        self.kite.set_access_token(saved)
        try:
            profile = self.kite.profile()
        except TokenException:
            self.invalidate_local()
            return False
        except Exception:
            self.kite.set_access_token("")
            raise

        self.is_authenticated = True
        console.print(
            f"[bold green]Session restored for {profile.get('user_name', 'User')}.[/bold green]"
        )
        return True

    def authenticate(self, force_browser: bool = False) -> None:
        if not force_browser and self.try_reuse_token():
            return

        with HTTPServer(("127.0.0.1", 8000), _AuthHandler) as server:
            server.request_token = None
            server.timeout = 1

            console.print("[cyan]Opening Zerodha login...[/cyan]")
            webbrowser.open(self.kite.login_url())
            console.print("[yellow]Waiting for authentication on 127.0.0.1:8000...[/yellow]")

            deadline = time.monotonic() + 600
            while not server.request_token:
                if time.monotonic() >= deadline:
                    raise TimeoutError("Login timed out.")
                server.handle_request()

            session = self.kite.generate_session(server.request_token, api_secret=self.api_secret)
            access_token = session["access_token"]
            self.kite.set_access_token(access_token)
            self.save_token(access_token)
            self.is_authenticated = True
            console.print("[bold green]Authentication successful![/bold green]")

    def logout(self) -> None:
        if self.is_authenticated:
            try:
                self.kite.invalidate_access_token()
            except Exception:
                pass
        self.invalidate_local()
        console.print("[yellow]Logged out. Saved session cleared.[/yellow]")
        console.print("[dim]Type 'login' to sign in again, or 'exit' to quit.[/dim]")
