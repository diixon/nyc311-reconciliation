"""Typed view over config/pipeline.yml."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parent.parent.parent


@dataclass(frozen=True)
class Landing:
    page_size: int
    timeout_seconds: int
    max_attempts: int
    base_delay_ms: int
    cap_delay_ms: int
    app_token_env: str
    order_by: str = ""


@dataclass(frozen=True)
class Config:
    domain: str
    dataset_id: str
    columns: tuple[str, ...]
    window_start: str
    window_end: str
    landing: Landing
    database: Path
    lock_file: Path
    busy_timeout_ms: int
    excel_path: Path
    exceptions_sample_rows: int
    rules_path: Path

    @property
    def dataset_url(self) -> str:
        return f"https://{self.domain}/resource/{self.dataset_id}.json"


def load(path: Path | None = None) -> Config:
    raw = yaml.safe_load((path or ROOT / "config" / "pipeline.yml").read_text(encoding="utf-8"))
    return Config(
        domain=raw["dataset"]["domain"],
        dataset_id=raw["dataset"]["id"],
        columns=tuple(raw["dataset"]["columns"]),
        window_start=raw["window"]["start"],
        window_end=raw["window"]["end"],
        landing=Landing(**raw["landing"]),
        database=ROOT / raw["storage"]["database"],
        lock_file=ROOT / raw["storage"]["lock_file"],
        busy_timeout_ms=raw["storage"]["busy_timeout_ms"],
        excel_path=ROOT / raw["excel"]["path"],
        exceptions_sample_rows=raw["excel"]["exceptions_sample_rows"],
        rules_path=ROOT / raw["rules"]["path"],
    )
