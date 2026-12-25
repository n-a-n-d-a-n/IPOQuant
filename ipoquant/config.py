import os
import shutil
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
ENV_FILE = BASE_DIR / ".env"
TOKEN_FILE = BASE_DIR / "access_token.txt"
EXPORTS_DIR = BASE_DIR / "exports"
WATCHLIST_FILE = BASE_DIR / "watchlist.json"
JOURNAL_FILE = BASE_DIR / "journal.json"
CACHE_DIR = BASE_DIR / "cache"
HISTORY_FILE = BASE_DIR / ".ipoquant_history"

GMPTODAY_GMP_URL = "https://gmptoday.in/api/gmp.json"
GMPTODAY_PERF_URL = "https://gmptoday.in/api/performance.json"
GMPTODAY_ACCURACY_URL = "https://gmptoday.in/api/accuracy.json"

DEFAULT_CACHE_TTL = 600  # 10 minutes
STRIPPED_KITE_ENV_VARS = ("KITE_API_KEY", "KITE_API_SECRET", "KITE_ACCESS_TOKEN")


def find_kite_cli() -> str | None:
    exe = shutil.which("kite")
    if exe:
        return exe
    candidate = Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "kite" / "kite.exe"
    return str(candidate) if candidate.exists() else None


def clean_kite_env() -> dict[str, str]:
    """Return a copy of os.environ without Kite Connect keys so kite.exe uses its built-in key."""
    env = os.environ.copy()
    for var in STRIPPED_KITE_ENV_VARS:
        env.pop(var, None)
    return env
