"""Polite cached HTTP fetching shared by all sources.

Every download is cached on disk, so a rebuild never re-hits a site, and
requests to the same host are spaced out to respect rate limits.
"""
from __future__ import annotations

import hashlib
import time
from pathlib import Path
from urllib.parse import urlparse

import requests

from footy.config import CACHE

USER_AGENT = "footy-research/0.1 (personal, non-commercial)"
_last_hit: dict[str, float] = {}


class FetchError(RuntimeError):
    pass


def fetch(url: str, *, min_interval: float = 1.0, refresh: bool = False,
          cache_dir: Path | None = None, timeout: float = 60.0) -> bytes:
    """Return the body of ``url``, from cache when possible.

    ``min_interval`` is the minimum gap in seconds between requests to the
    same host. Raises FetchError on HTTP errors or network refusal.
    """
    cache_dir = cache_dir or CACHE
    host = urlparse(url).netloc
    key = hashlib.sha1(url.encode()).hexdigest()[:16]
    path = cache_dir / host / f"{key}_{Path(urlparse(url).path).name or 'index'}"
    if path.exists() and not refresh:
        return path.read_bytes()

    wait = _last_hit.get(host, 0) + min_interval - time.monotonic()
    if wait > 0:
        time.sleep(wait)
    try:
        resp = requests.get(url, headers={"User-Agent": USER_AGENT}, timeout=timeout)
    except requests.RequestException as exc:  # proxy refusal, DNS, timeouts
        raise FetchError(f"{url}: {exc}") from exc
    finally:
        _last_hit[host] = time.monotonic()
    if resp.status_code != 200:
        raise FetchError(f"{url}: HTTP {resp.status_code}")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(resp.content)
    return resp.content
