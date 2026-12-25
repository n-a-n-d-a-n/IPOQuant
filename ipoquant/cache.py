import json
import time
from pathlib import Path

import requests

from .config import CACHE_DIR, DEFAULT_CACHE_TTL


def _cache_path(cache_key: str) -> Path:
    return CACHE_DIR / f"{cache_key}.json"


def clear_cache() -> int:
    if not CACHE_DIR.exists():
        return 0
    count = 0
    for f in CACHE_DIR.glob("*.json"):
        f.unlink(missing_ok=True)
        count += 1
    return count


def fetch_json_cached(
    url: str,
    cache_key: str,
    ttl: int = DEFAULT_CACHE_TTL,
    force_refresh: bool = False,
) -> tuple[dict, str]:
    """Fetch JSON with local TTL cache and stale-cache fallback.

    Returns (data, source_label) where source_label is 'live', 'cache', or 'stale-cache'.
    """
    path = _cache_path(cache_key)
    now = time.time()

    if not force_refresh and path.exists():
        try:
            age = now - path.stat().st_mtime
            if age < ttl:
                data = json.loads(path.read_text(encoding="utf-8"))
                mins = int(age // 60)
                return data, f"cache ({mins}m old)" if mins > 0 else "cache (<1m old)"
        except Exception:
            pass

    try:
        resp = requests.get(url, headers={"Accept": "application/json"}, timeout=10)
        resp.raise_for_status()
        data = resp.json()
        CACHE_DIR.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data), encoding="utf-8")
        return data, "live"
    except requests.RequestException:
        if path.exists():
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
                return data, "stale-cache (offline)"
            except Exception:
                pass
        raise
