"""Landing: pull the window from Socrata, one page at a time, exactly as returned.

Retry policy: up to max_attempts with full jitter between attempts (a uniform draw between
0 and the exponential ceiling), so several refreshes started at the same moment do not hit
the API in lockstep. Every attempt has a hard timeout. A page that never arrives fails the
run; nothing is written for that page and the run is marked failed.
"""
from __future__ import annotations

import hashlib
import json
import os
import random
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from .config import Config


class LandingError(RuntimeError):
    pass


def _request(url: str, timeout: int, headers: dict) -> bytes:
    request = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(request, timeout=timeout) as response:
        if response.status != 200:
            raise LandingError(f"HTTP {response.status} from {url}")
        return response.read()


def _get_with_retry(cfg: Config, url: str) -> tuple[bytes, int, list[int]]:
    headers = {"Accept": "application/json"}
    token = os.environ.get(cfg.landing.app_token_env)
    if token:
        headers["X-App-Token"] = token
    delays: list[int] = []
    last_error: Exception | None = None
    for attempt in range(1, cfg.landing.max_attempts + 1):
        try:
            return _request(url, cfg.landing.timeout_seconds, headers), attempt, delays
        except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, LandingError) as exc:
            last_error = exc
            if attempt == cfg.landing.max_attempts:
                break
            ceiling = min(cfg.landing.cap_delay_ms, cfg.landing.base_delay_ms * 2 ** (attempt - 1))
            wait = random.randint(0, ceiling)
            delays.append(wait)
            time.sleep(wait / 1000)
    raise LandingError(
        f"{cfg.dataset_id} page did not arrive after {cfg.landing.max_attempts} attempts "
        f"({last_error}); the run stopped instead of writing a partial window"
    )


def _where(cfg: Config) -> str:
    return (f"created_date >= '{cfg.window_start}T00:00:00' "
            f"AND created_date < '{cfg.window_end}T00:00:00'")


def count_rows(cfg: Config) -> int:
    query = urllib.parse.urlencode({"$select": "count(1) as n", "$where": _where(cfg)})
    body, _, _ = _get_with_retry(cfg, f"{cfg.dataset_url}?{query}")
    return int(json.loads(body)[0]["n"])


def land_window(conn, cfg: Config, run_id: int) -> dict:
    total = count_rows(cfg)
    landed = 0
    pages = 0
    delays: list[int] = []
    for offset in range(0, total, cfg.landing.page_size):
        query = urllib.parse.urlencode({
            "$select": ",".join(cfg.columns),
            "$where": _where(cfg),
            # See the order_by note in config/pipeline.yml: an explicit order is stable but
            # costs a full sort on the server.
            "$limit": cfg.landing.page_size,
            "$offset": offset,
        })
        if cfg.landing.order_by:
            query = f"{query}&" + urllib.parse.urlencode({"$order": cfg.landing.order_by})
        body, _, page_delays = _get_with_retry(cfg, f"{cfg.dataset_url}?{query}")
        delays.extend(page_delays)
        records = json.loads(body)
        if not records:
            break
        conn.executemany(
            "insert into raw.requests (run_id, page_index, row_index, unique_key, payload) values (?, ?, ?, ?, ?)",
            [(run_id, pages, index, record.get("unique_key"), json.dumps(record, sort_keys=True))
             for index, record in enumerate(records)],
        )
        conn.execute(
            "insert into audit.page (run_id, page_index, offset_rows, row_count, sha256, fetched_at) "
            "values (?, ?, ?, ?, ?, ?)",
            (run_id, pages, offset, len(records),
             hashlib.sha256(body).hexdigest(), datetime.now(timezone.utc).isoformat(timespec="seconds")),
        )
        landed += len(records)
        pages += 1
    return {"rows": landed, "pages": pages, "declared_total": total, "retry_delays_ms": delays}
