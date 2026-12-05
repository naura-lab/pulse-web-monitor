# pulse-web-monitor

Async Python CLI that collects structured JSON and RSS/Atom feeds concurrently, diffs record hashes against local SQLite state (`NEW`, `UPDATED`, `UNCHANGED`), and exports formula-safe CSV files alongside a self-contained dark-mode HTML dashboard report. Ships with a PyInstaller specification (`build_exe.spec`) for standalone Windows `.exe` distribution.

## Problem

Ad-hoc monitoring scripts typically re-dump full endpoint responses on every cron run without tracking item-level state transitions, fail entirely when one upstream host times out, or emit raw CSV cells susceptible to spreadsheet formula injection (`=`, `+`, `-`, `@`). Non-technical operations teams on Windows also frequently need a single portable `.exe` binary that runs from Task Scheduler without managing a Python runtime.

`pulse-web-monitor` solves these operational constraints:
- Bounded-concurrency `httpx.AsyncClient` collection isolates slow or failing endpoints so healthy sources still complete and report.
- SQLite (`WAL` mode) stores canonical SHA-256 content hashes per `(source, item_id)` pair to classify every record as `NEW`, `UPDATED`, or `UNCHANGED` across runs.
- Exporters write both UTF-8 formula-escaped CSV (`pulse_diff.csv`) and a zero-dependency dark HTML dashboard (`pulse_dashboard.html`) with strict HTML escaping.

## Architecture

```mermaid
flowchart LR
    CFG["feeds.example.json\nSource Specs"] --> CLI["CLI Runner\npulse_monitor.cli"]
    CLI --> COL["AsyncFeedCollector\nhttpx + Semaphore"]
    COL --> J["JSON Dot-Path Parser"]
    COL --> R["RSS 2.0 / Atom XML Parser"]
    J --> DIFF["StateDiffStore\nSQLite WAL Hash Diff"]
    R --> DIFF
    DIFF --> CSV["Formula-Safe CSV\nreports/pulse_diff.csv"]
    DIFF --> HTML["Dark HTML Dashboard\nreports/pulse_dashboard.html"]
```

## Quickstart

### 1. Run from Python source

Requires Python 3.11+.

```bash
python -m venv .venv
# Windows PowerShell
.venv\Scripts\Activate.ps1
# Linux / macOS
# source .venv/bin/activate

pip install -r requirements.txt
python -m pulse_monitor --config feeds.example.json --db data/pulse_state.db --out-dir reports
```

Exit codes:
- `0` — At least one source succeeded; `pulse_diff.csv` and `pulse_dashboard.html` written to `--out-dir`.
- `1` — All configured sources failed HTTP or parsing checks.
- `2` — Configuration file missing or invalid.

### 2. Package as a standalone Windows `.exe`

`build_exe.spec` bundles `pulse_monitor`, `httpx`, `httpcore`, and `anyio` into a single-file Windows console executable (`dist\pulse-web-monitor.exe`) suitable for Windows Task Scheduler or client handoff:

```powershell
pip install pyinstaller
pyinstaller build_exe.spec --clean --noconfirm

.\dist\pulse-web-monitor.exe --config feeds.example.json --db data\pulse_state.db --out-dir reports
```

## Testing

All HTTP calls are mocked offline via `httpx.MockTransport` so tests run deterministically with zero external network traffic.

```bash
pytest -v
```

Covered scenarios:
- Feed configuration parsing, URL validation, and duplicate source rejection.
- Nested JSON dot-path extraction (`data.components`) and RSS 2.0 / Atom `<entry>` XML parsing.
- Multi-run SQLite state transitions (`NEW` -> `UPDATED` / `UNCHANGED`) with partial upstream `HTTP 502` fault isolation.
- Spreadsheet formula-injection sanitization and XSS HTML escaping in the generated dark dashboard.
- End-to-end CLI execution and failure exit code verification.

## Structure

```text
pulse-web-monitor/
├── pulse_monitor/
│   ├── __init__.py
│   ├── __main__.py            # Module & PyInstaller entrypoint
│   ├── cli.py                 # Argument parser, pipeline runner & exit codes
│   ├── config.py              # SourceSpec & JSON config validation
│   ├── exporters.py           # Formula-safe CSV & dark HTML dashboard writer
│   ├── fetcher.py             # Async httpx collector + JSON/RSS/Atom parsers
│   └── state.py               # SQLite WAL hash diffing & run history
├── tests/
│   └── test_pulse_monitor.py  # Offline deterministic pytest suite
├── build_exe.spec             # Single-file Windows .exe PyInstaller spec
├── feeds.example.json         # Sample public JSON & RSS source definitions
├── .gitignore
├── LICENSE
├── pyproject.toml
├── requirements.txt
└── README.md
```
