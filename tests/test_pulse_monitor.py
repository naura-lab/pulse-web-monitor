"""Offline deterministic pytest suite for pulse-web-monitor."""

from __future__ import annotations

import asyncio
import csv
import json
from pathlib import Path

import httpx
import pytest

from pulse_monitor.cli import execute_pipeline
from pulse_monitor.config import MonitorConfigError, SourceSpec, load_monitor_config
from pulse_monitor.exporters import export_csv_report, export_html_dashboard, sanitize_csv_cell
from pulse_monitor.fetcher import AsyncFeedCollector, parse_json_feed, parse_rss_or_atom_feed
from pulse_monitor.state import StateDiffStore

REPO_ROOT = Path(__file__).resolve().parents[1]


def test_example_config_and_validation(tmp_path: Path) -> None:
    cfg = load_monitor_config(REPO_ROOT / "feeds.example.json")
    assert len(cfg.sources) == 3
    assert cfg.concurrency == 4

    bad_cfg = tmp_path / "bad.json"
    bad_cfg.write_text(json.dumps({"sources": [{"name": "a", "url": "ftp://bad"}]}), encoding="utf-8")
    with pytest.raises(MonitorConfigError):
        load_monitor_config(bad_cfg)


def test_json_and_rss_parsers() -> None:
    json_spec = SourceSpec(
        name="status_api",
        url="https://status.example.com/api.json",
        format="json",
        items_path="data.components",
        id_field="id",
        title_field="name",
        summary_field="status",
    )
    raw_json = json.dumps(
        {
            "data": {
                "components": [
                    {"id": "comp-1", "name": "API Gateway", "status": "operational"},
                    {"id": "comp-2", "name": "Webhook Workers", "status": "degraded_performance"},
                ]
            }
        }
    )
    json_items = parse_json_feed(raw_json, json_spec)
    assert len(json_items) == 2
    assert json_items[0].item_id == "comp-1"
    assert json_items[1].summary == "degraded_performance"

    rss_spec = SourceSpec(name="release_rss", url="https://blog.example.com/rss.xml", format="rss")
    raw_rss = """<?xml version="1.0" encoding="UTF-8"?>
    <rss version="2.0">
      <channel>
        <title>Releases</title>
        <item>
          <guid>rel-1.2.0</guid>
          <title>Release 1.2.0</title>
          <link>https://blog.example.com/1-2-0</link>
          <description>Security patch</description>
          <pubDate>Sat, 05 Dec 2026 18:00:00 GMT</pubDate>
        </item>
      </channel>
    </rss>"""
    rss_items = parse_rss_or_atom_feed(raw_rss, rss_spec)
    assert len(rss_items) == 1
    assert rss_items[0].item_id == "rel-1.2.0"
    assert rss_items[0].title == "Release 1.2.0"


def test_sqlite_state_diff_transitions_and_exports(tmp_path: Path) -> None:
    version = {"status": "operational"}

    def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "status.example.com":
            return httpx.Response(
                200,
                json={
                    "items": [
                        {
                            "id": "svc-auth",
                            "title": "=Auth <script>alert(1)</script>",
                            "summary": version["status"],
                            "url": "https://status.example.com/auth",
                        },
                        {
                            "id": "svc-db",
                            "title": "Primary Database",
                            "summary": "operational",
                            "url": "https://status.example.com/db",
                        },
                    ]
                },
            )
        return httpx.Response(502, text="Bad Gateway")

    sources = (
        SourceSpec(
            name="status_json",
            url="https://status.example.com/items.json",
            format="json",
            items_path="items",
        ),
        SourceSpec(
            name="flaky_rss",
            url="https://flaky.example.com/feed.xml",
            format="rss",
        ),
    )

    db_path = tmp_path / "state.db"
    store = StateDiffStore(db_path)
    collector = AsyncFeedCollector(concurrency=2, transport=httpx.MockTransport(mock_handler))

    # Run 1: 2 NEW items from healthy source, 1 failed source isolated
    res1 = asyncio.run(collector.collect_all(sources))
    sum1 = store.apply_fetch_results(res1)
    assert sum1.sources_ok == 1
    assert sum1.sources_failed == 1
    assert sum1.new_count == 2
    assert sum1.updated_count == 0
    assert sum1.unchanged_count == 0

    # Run 2: Mutate svc-auth summary -> 1 UPDATED, 1 UNCHANGED
    version["status"] = "major_outage"
    res2 = asyncio.run(collector.collect_all(sources))
    sum2 = store.apply_fetch_results(res2)
    assert sum2.new_count == 0
    assert sum2.updated_count == 1
    assert sum2.unchanged_count == 1

    csv_file = export_csv_report(sum2, tmp_path / "diff.csv")
    html_file = export_html_dashboard(sum2, res2, tmp_path / "dashboard.html")

    rows = list(csv.DictReader(csv_file.open(encoding="utf-8")))
    assert len(rows) == 2
    assert rows[0]["change_type"] == "UPDATED"
    # Formula injection prefix escaped with leading single quote
    assert rows[0]["title"].startswith("'=Auth")

    html_text = html_file.read_text(encoding="utf-8")
    assert "&lt;script&gt;alert(1)&lt;/script&gt;" in html_text
    assert "<script>alert(1)</script>" not in html_text
    assert "HTTP 502" in html_text


def test_cli_pipeline_end_to_end_and_exit_codes(tmp_path: Path) -> None:
    cfg_path = tmp_path / "feeds.json"
    cfg_path.write_text(
        json.dumps(
            {
                "concurrency": 2,
                "timeout_seconds": 5.0,
                "sources": [
                    {
                        "name": "local_mock_rss",
                        "url": "https://mock.example.org/rss.xml",
                        "format": "rss",
                    }
                ],
            }
        ),
        encoding="utf-8",
    )

    rss_body = """<?xml version="1.0"?>
    <feed xmlns="http://www.w3.org/2005/Atom">
      <entry>
        <id>atom-1</id>
        <title>Edge Node Deployed</title>
        <link href="https://mock.example.org/posts/1" />
        <summary>All checks green.</summary>
        <updated>2026-12-05T19:00:00Z</updated>
      </entry>
    </feed>"""

    ok_code = asyncio.run(
        execute_pipeline(
            config_path=cfg_path,
            db_path=tmp_path / "cli.db",
            out_dir=tmp_path / "reports",
            transport=httpx.MockTransport(lambda _: httpx.Response(200, text=rss_body)),
        )
    )
    assert ok_code == 0
    assert (tmp_path / "reports" / "pulse_diff.csv").is_file()
    assert (tmp_path / "reports" / "pulse_dashboard.html").is_file()

    # All sources failing returns exit code 1
    fail_code = asyncio.run(
        execute_pipeline(
            config_path=cfg_path,
            db_path=tmp_path / "cli.db",
            out_dir=tmp_path / "reports_fail",
            transport=httpx.MockTransport(lambda _: httpx.Response(503, text="unavailable")),
        )
    )
    assert fail_code == 1
    assert sanitize_csv_cell("@SUM(A1:A2)") == "'@SUM(A1:A2)"
