"""Configuration schema and loader for monitored JSON and RSS sources."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path


class MonitorConfigError(ValueError):
    """Raised when the monitor configuration file is missing or malformed."""


@dataclass(frozen=True)
class SourceSpec:
    name: str
    url: str
    format: str  # "json" | "rss"
    items_path: str = ""
    id_field: str = "id"
    title_field: str = "title"
    summary_field: str = "summary"
    url_field: str = "url"
    published_field: str = "published_at"


@dataclass(frozen=True)
class MonitorConfig:
    sources: tuple[SourceSpec, ...]
    concurrency: int = 4
    timeout_seconds: float = 15.0


def load_monitor_config(path: Path | str) -> MonitorConfig:
    cfg_path = Path(path)
    if not cfg_path.is_file():
        raise MonitorConfigError(f"Configuration file not found: {cfg_path}")

    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise MonitorConfigError(f"Invalid JSON in configuration file: {exc}") from exc

    if not isinstance(raw, dict):
        raise MonitorConfigError("Root configuration must be a JSON object.")

    raw_sources = raw.get("sources")
    if not isinstance(raw_sources, list) or not raw_sources:
        raise MonitorConfigError("Configuration must define a non-empty 'sources' list.")

    seen_names: set[str] = set()
    parsed_sources: list[SourceSpec] = []
    for entry in raw_sources:
        if not isinstance(entry, dict):
            raise MonitorConfigError("Each source entry must be a JSON object.")
        name = str(entry.get("name", "")).strip()
        url = str(entry.get("url", "")).strip()
        fmt = str(entry.get("format", "rss")).strip().lower()
        if not name or not url.startswith(("http://", "https://")):
            raise MonitorConfigError(f"Invalid source name or URL in entry: {entry!r}")
        if fmt not in ("json", "rss"):
            raise MonitorConfigError(f"Unsupported format {fmt!r} for source {name!r} (expected 'json' or 'rss').")
        if name in seen_names:
            raise MonitorConfigError(f"Duplicate source name: {name!r}")
        seen_names.add(name)

        parsed_sources.append(
            SourceSpec(
                name=name,
                url=url,
                format=fmt,
                items_path=str(entry.get("items_path", "")).strip(),
                id_field=str(entry.get("id_field", "id")).strip(),
                title_field=str(entry.get("title_field", "title")).strip(),
                summary_field=str(entry.get("summary_field", "summary")).strip(),
                url_field=str(entry.get("url_field", "url")).strip(),
                published_field=str(entry.get("published_field", "published_at")).strip(),
            )
        )

    concurrency = int(raw.get("concurrency", 4))
    timeout_seconds = float(raw.get("timeout_seconds", 15.0))
    if concurrency < 1 or timeout_seconds <= 0:
        raise MonitorConfigError("concurrency must be >= 1 and timeout_seconds must be > 0.")

    return MonitorConfig(
        sources=tuple(parsed_sources),
        concurrency=concurrency,
        timeout_seconds=timeout_seconds,
    )
