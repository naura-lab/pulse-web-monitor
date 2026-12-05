"""SQLite state persistence and deterministic feed diffing."""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Sequence

from pulse_monitor.fetcher import FeedItem, SourceFetchResult


@dataclass(frozen=True)
class DiffRecord:
    change_type: str  # "NEW" | "UPDATED" | "UNCHANGED"
    item: FeedItem
    previous_hash: str = ""


@dataclass(frozen=True)
class DiffSummary:
    run_id: int
    generated_at: str
    records: tuple[DiffRecord, ...]
    new_count: int
    updated_count: int
    unchanged_count: int
    sources_ok: int
    sources_failed: int


class StateDiffStore:
    """SQLite-backed state store tracking item hashes across monitoring runs."""

    def __init__(self, db_path: Path | str) -> None:
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._init_schema()

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10.0)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL;")
        return conn

    def _init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS feed_state (
                    source TEXT NOT NULL,
                    item_id TEXT NOT NULL,
                    title TEXT NOT NULL,
                    url TEXT NOT NULL,
                    summary TEXT NOT NULL,
                    published_at TEXT NOT NULL,
                    content_hash TEXT NOT NULL,
                    first_seen_at TEXT NOT NULL,
                    last_seen_at TEXT NOT NULL,
                    PRIMARY KEY (source, item_id)
                );

                CREATE TABLE IF NOT EXISTS monitor_runs (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    ran_at TEXT NOT NULL,
                    sources_ok INTEGER NOT NULL,
                    sources_failed INTEGER NOT NULL,
                    new_count INTEGER NOT NULL,
                    updated_count INTEGER NOT NULL,
                    unchanged_count INTEGER NOT NULL
                );
                """
            )

    def apply_fetch_results(self, results: Sequence[SourceFetchResult]) -> DiffSummary:
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        records: list[DiffRecord] = []
        new_count = 0
        updated_count = 0
        unchanged_count = 0
        sources_ok = sum(1 for r in results if r.ok)
        sources_failed = sum(1 for r in results if not r.ok)

        with self._connect() as conn:
            for res in results:
                if not res.ok:
                    continue
                for item in res.items:
                    existing = conn.execute(
                        "SELECT content_hash FROM feed_state WHERE source = ? AND item_id = ?",
                        (item.source, item.item_id),
                    ).fetchone()

                    if existing is None:
                        change_type = "NEW"
                        prev_hash = ""
                        new_count += 1
                        conn.execute(
                            """
                            INSERT INTO feed_state
                                (source, item_id, title, url, summary, published_at, content_hash, first_seen_at, last_seen_at)
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                item.source,
                                item.item_id,
                                item.title,
                                item.url,
                                item.summary,
                                item.published_at,
                                item.content_hash,
                                now_iso,
                                now_iso,
                            ),
                        )
                    elif str(existing["content_hash"]) != item.content_hash:
                        change_type = "UPDATED"
                        prev_hash = str(existing["content_hash"])
                        updated_count += 1
                        conn.execute(
                            """
                            UPDATE feed_state
                            SET title = ?, url = ?, summary = ?, published_at = ?, content_hash = ?, last_seen_at = ?
                            WHERE source = ? AND item_id = ?
                            """,
                            (
                                item.title,
                                item.url,
                                item.summary,
                                item.published_at,
                                item.content_hash,
                                now_iso,
                                item.source,
                                item.item_id,
                            ),
                        )
                    else:
                        change_type = "UNCHANGED"
                        prev_hash = str(existing["content_hash"])
                        unchanged_count += 1
                        conn.execute(
                            "UPDATE feed_state SET last_seen_at = ? WHERE source = ? AND item_id = ?",
                            (now_iso, item.source, item.item_id),
                        )

                    records.append(DiffRecord(change_type=change_type, item=item, previous_hash=prev_hash))

            cur = conn.execute(
                """
                INSERT INTO monitor_runs
                    (ran_at, sources_ok, sources_failed, new_count, updated_count, unchanged_count)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (now_iso, sources_ok, sources_failed, new_count, updated_count, unchanged_count),
            )
            run_id = int(cur.lastrowid or 0)

        # Sort so NEW and UPDATED surface at the top of exported reports
        priority = {"NEW": 0, "UPDATED": 1, "UNCHANGED": 2}
        records.sort(key=lambda r: (priority.get(r.change_type, 9), r.item.source, r.item.item_id))

        return DiffSummary(
            run_id=run_id,
            generated_at=now_iso,
            records=tuple(records),
            new_count=new_count,
            updated_count=updated_count,
            unchanged_count=unchanged_count,
            sources_ok=sources_ok,
            sources_failed=sources_failed,
        )
