"""Command-line interface for pulse-web-monitor."""

from __future__ import annotations

import argparse
import asyncio
import sys
from pathlib import Path
from typing import Sequence

import httpx

from pulse_monitor.config import MonitorConfigError, load_monitor_config
from pulse_monitor.exporters import export_csv_report, export_html_dashboard
from pulse_monitor.fetcher import AsyncFeedCollector
from pulse_monitor.state import StateDiffStore


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="pulse-monitor",
        description="Fetch JSON/RSS endpoints concurrently, diff against SQLite state, and export CSV + dark HTML reports.",
    )
    parser.add_argument(
        "--config",
        default="feeds.example.json",
        help="Path to JSON feed configuration file (default: feeds.example.json).",
    )
    parser.add_argument(
        "--db",
        default="data/pulse_state.db",
        help="Path to local SQLite state file (default: data/pulse_state.db).",
    )
    parser.add_argument(
        "--out-dir",
        default="reports",
        help="Output directory for pulse_diff.csv and pulse_dashboard.html (default: reports).",
    )
    return parser


async def execute_pipeline(
    *,
    config_path: Path | str,
    db_path: Path | str,
    out_dir: Path | str,
    transport: httpx.AsyncBaseTransport | None = None,
) -> int:
    cfg = load_monitor_config(config_path)
    collector = AsyncFeedCollector(
        concurrency=cfg.concurrency,
        timeout_seconds=cfg.timeout_seconds,
        transport=transport,
    )
    results = await collector.collect_all(cfg.sources)
    store = StateDiffStore(db_path)
    summary = store.apply_fetch_results(results)

    out_base = Path(out_dir)
    csv_path = export_csv_report(summary, out_base / "pulse_diff.csv")
    html_path = export_html_dashboard(summary, results, out_base / "pulse_dashboard.html")

    print(
        f"[pulse-monitor] run=#{summary.run_id} sources_ok={summary.sources_ok}/{len(results)} "
        f"new={summary.new_count} updated={summary.updated_count} unchanged={summary.unchanged_count}"
    )
    print(f"[pulse-monitor] csv={csv_path} html={html_path}")

    if summary.sources_ok == 0 and len(results) > 0:
        return 1
    return 0


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return asyncio.run(
            execute_pipeline(
                config_path=args.config,
                db_path=args.db,
                out_dir=args.out_dir,
            )
        )
    except MonitorConfigError as exc:
        print(f"[pulse-monitor config error] {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
