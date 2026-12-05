"""Formula-safe CSV and self-contained dark HTML dashboard report exporters."""

from __future__ import annotations

import csv
import html
from pathlib import Path
from typing import Sequence

from pulse_monitor.fetcher import SourceFetchResult
from pulse_monitor.state import DiffSummary

FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def sanitize_csv_cell(value: str) -> str:
    text = str(value or "")
    if text.startswith(FORMULA_PREFIXES):
        return f"'{text}"
    return text


def export_csv_report(summary: DiffSummary, output_path: Path | str) -> Path:
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    headers = [
        "change_type",
        "source",
        "item_id",
        "title",
        "summary",
        "url",
        "published_at",
        "content_hash",
        "previous_hash",
    ]
    with dest.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(headers)
        for rec in summary.records:
            writer.writerow(
                [
                    sanitize_csv_cell(rec.change_type),
                    sanitize_csv_cell(rec.item.source),
                    sanitize_csv_cell(rec.item.item_id),
                    sanitize_csv_cell(rec.item.title),
                    sanitize_csv_cell(rec.item.summary),
                    sanitize_csv_cell(rec.item.url),
                    sanitize_csv_cell(rec.item.published_at),
                    sanitize_csv_cell(rec.item.content_hash),
                    sanitize_csv_cell(rec.previous_hash),
                ]
            )
    return dest


def export_html_dashboard(
    summary: DiffSummary,
    fetch_results: Sequence[SourceFetchResult],
    output_path: Path | str,
) -> Path:
    dest = Path(output_path)
    dest.parent.mkdir(parents=True, exist_ok=True)

    latencies = [r.latency_ms for r in fetch_results if r.ok]
    avg_latency = round(sum(latencies) / len(latencies), 1) if latencies else 0.0

    source_rows: list[str] = []
    for res in fetch_results:
        badge_cls = "ok" if res.ok else "err"
        badge_txt = f"HTTP {res.status_code}" if res.ok else (res.error or "FAILED")
        source_rows.append(
            "<tr>"
            f"<td class='mono'>{html.escape(res.source)}</td>"
            f"<td><span class='badge {badge_cls}'>{html.escape(badge_txt)}</span></td>"
            f"<td class='mono'>{res.latency_ms:.1f} ms</td>"
            f"<td class='mono'>{len(res.items)}</td>"
            f"<td class='muted'>{html.escape(res.url)}</td>"
            "</tr>"
        )

    diff_rows: list[str] = []
    for rec in summary.records:
        cls = rec.change_type.lower()
        safe_url = html.escape(rec.item.url) if rec.item.url.startswith(("http://", "https://")) else "#"
        diff_rows.append(
            "<tr>"
            f"<td><span class='badge {cls}'>{html.escape(rec.change_type)}</span></td>"
            f"<td class='mono'>{html.escape(rec.item.source)}</td>"
            f"<td><a href='{safe_url}' target='_blank' rel='noopener noreferrer'>{html.escape(rec.item.title)}</a>"
            f"<div class='sub'>{html.escape(rec.item.summary[:180])}</div></td>"
            f"<td class='mono muted'>{html.escape(rec.item.content_hash[:12])}</td>"
            f"<td class='mono muted'>{html.escape(rec.item.published_at or '-')}</td>"
            "</tr>"
        )

    if not diff_rows:
        diff_rows.append("<tr><td colspan='5' class='muted'>No items collected in this run.</td></tr>")

    document = f"""<!DOCTYPE html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Pulse Web Monitor — Run #{summary.run_id}</title>
  <style>
    :root {{
      --bg: #0b1120;
      --panel: #111827;
      --border: #1f2937;
      --text: #e5e7eb;
      --muted: #9ca3af;
      --accent: #38bdf8;
      --new-bg: rgba(16, 185, 129, 0.16);
      --new-fg: #34d399;
      --upd-bg: rgba(245, 158, 11, 0.18);
      --upd-fg: #fbbf24;
      --unc-bg: rgba(107, 114, 128, 0.18);
      --unc-fg: #9ca3af;
      --err-bg: rgba(239, 68, 68, 0.18);
      --err-fg: #f87171;
    }}
    * {{ box-sizing: border-box; }}
    body {{
      margin: 0;
      padding: 32px 24px;
      background: var(--bg);
      color: var(--text);
      font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
      line-height: 1.5;
    }}
    .wrap {{ max-width: 1160px; margin: 0 auto; }}
    header {{
      display: flex;
      justify-content: space-between;
      align-items: baseline;
      border-bottom: 1px solid var(--border);
      padding-bottom: 16px;
      margin-bottom: 24px;
    }}
    h1 {{ font-size: 1.35rem; margin: 0; letter-spacing: -0.01em; }}
    h2 {{ font-size: 1rem; margin: 28px 0 12px; color: var(--muted); text-transform: uppercase; letter-spacing: 0.06em; }}
    .meta {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 0.82rem; color: var(--muted); }}
    .kpis {{
      display: grid;
      grid-template-columns: repeat(auto-fit, minmax(170px, 1fr));
      gap: 14px;
    }}
    .card {{
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 8px;
      padding: 16px;
    }}
    .card .label {{ font-size: 0.78rem; color: var(--muted); text-transform: uppercase; }}
    .card .val {{ font-size: 1.6rem; font-weight: 700; margin-top: 4px; font-family: ui-monospace, Consolas, monospace; }}
    table {{
      width: 100%;
      border-collapse: collapse;
      background: var(--panel);
      border: 1px solid var(--border);
      border-radius: 8px;
      overflow: hidden;
      font-size: 0.88rem;
    }}
    th, td {{
      padding: 10px 14px;
      text-align: left;
      border-bottom: 1px solid var(--border);
      vertical-align: top;
    }}
    th {{ color: var(--muted); font-weight: 600; font-size: 0.78rem; text-transform: uppercase; }}
    tr:last-child td {{ border-bottom: none; }}
    a {{ color: var(--accent); text-decoration: none; font-weight: 500; }}
    a:hover {{ text-decoration: underline; }}
    .sub {{ font-size: 0.8rem; color: var(--muted); margin-top: 3px; }}
    .mono {{ font-family: ui-monospace, SFMono-Regular, Consolas, monospace; font-size: 0.82rem; }}
    .muted {{ color: var(--muted); }}
    .badge {{
      display: inline-block;
      padding: 2px 8px;
      border-radius: 4px;
      font-size: 0.74rem;
      font-weight: 600;
      font-family: ui-monospace, Consolas, monospace;
    }}
    .badge.new, .badge.ok {{ background: var(--new-bg); color: var(--new-fg); }}
    .badge.updated {{ background: var(--upd-bg); color: var(--upd-fg); }}
    .badge.unchanged {{ background: var(--unc-bg); color: var(--unc-fg); }}
    .badge.err {{ background: var(--err-bg); color: var(--err-fg); }}
  </style>
</head>
<body>
  <div class="wrap">
    <header>
      <h1>Pulse Web Monitor // State Diff Report</h1>
      <div class="meta">Run #{summary.run_id} &middot; {html.escape(summary.generated_at)}</div>
    </header>

    <section class="kpis">
      <div class="card"><div class="label">Sources Healthy</div><div class="val">{summary.sources_ok}/{summary.sources_ok + summary.sources_failed}</div></div>
      <div class="card"><div class="label">Avg Latency</div><div class="val">{avg_latency:.1f} ms</div></div>
      <div class="card"><div class="label">New Records</div><div class="val" style="color:var(--new-fg)">{summary.new_count}</div></div>
      <div class="card"><div class="label">Updated Records</div><div class="val" style="color:var(--upd-fg)">{summary.updated_count}</div></div>
      <div class="card"><div class="label">Unchanged</div><div class="val">{summary.unchanged_count}</div></div>
    </section>

    <h2>Source Telemetry</h2>
    <table>
      <thead>
        <tr><th>Source</th><th>Status</th><th>Latency</th><th>Items</th><th>Endpoint</th></tr>
      </thead>
      <tbody>
        {''.join(source_rows)}
      </tbody>
    </table>

    <h2>State Diff Stream</h2>
    <table>
      <thead>
        <tr><th>State</th><th>Source</th><th>Record</th><th>Hash</th><th>Published</th></tr>
      </thead>
      <tbody>
        {''.join(diff_rows)}
      </tbody>
    </table>
  </div>
</body>
</html>
"""
    dest.write_text(document, encoding="utf-8")
    return dest
