"""Concurrent async HTTP feed collector for structured JSON and RSS/Atom XML endpoints."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from typing import Any, Sequence

import httpx

from pulse_monitor.config import SourceSpec


@dataclass(frozen=True)
class FeedItem:
    source: str
    item_id: str
    title: str
    url: str
    summary: str
    published_at: str
    content_hash: str


@dataclass(frozen=True)
class SourceFetchResult:
    source: str
    url: str
    ok: bool
    status_code: int
    latency_ms: float
    items: tuple[FeedItem, ...]
    error: str = ""


def compute_content_hash(title: str, summary: str, url: str) -> str:
    payload = f"{title.strip()}|{summary.strip()}|{url.strip()}"
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:24]


def _extract_nested(data: Any, dot_path: str) -> Any:
    if not dot_path:
        return data
    current = data
    for key in dot_path.split("."):
        if isinstance(current, dict):
            current = current.get(key)
        else:
            return None
    return current


def parse_json_feed(raw_text: str, spec: SourceSpec) -> list[FeedItem]:
    root = json.loads(raw_text)
    target = _extract_nested(root, spec.items_path)
    if isinstance(target, dict):
        records = [target]
    elif isinstance(target, list):
        records = [r for r in target if isinstance(r, dict)]
    else:
        raise ValueError(f"JSON path {spec.items_path!r} did not resolve to a list or object")

    parsed: list[FeedItem] = []
    for idx, entry in enumerate(records):
        title = str(entry.get(spec.title_field) or "").strip()
        url = str(entry.get(spec.url_field) or spec.url).strip()
        summary = str(entry.get(spec.summary_field) or "").strip()
        published = str(entry.get(spec.published_field) or "").strip()
        raw_id = entry.get(spec.id_field) or url or title or f"idx-{idx}"
        item_id = str(raw_id).strip()
        parsed.append(
            FeedItem(
                source=spec.name,
                item_id=item_id,
                title=title or item_id,
                url=url,
                summary=summary,
                published_at=published,
                content_hash=compute_content_hash(title, summary, url),
            )
        )
    return parsed


def _local_tag(tag: str) -> str:
    return tag.rsplit("}", 1)[-1] if "}" in tag else tag


def _child_text(elem: ET.Element, candidates: Sequence[str]) -> str:
    wanted = set(candidates)
    for child in elem:
        if _local_tag(child.tag) in wanted:
            if child.text and child.text.strip():
                return child.text.strip()
            href = child.attrib.get("href", "").strip()
            if href:
                return href
    return ""


def parse_rss_or_atom_feed(raw_xml: str, spec: SourceSpec) -> list[FeedItem]:
    root = ET.fromstring(raw_xml)
    entries: list[ET.Element] = []
    for elem in root.iter():
        if _local_tag(elem.tag) in ("item", "entry"):
            entries.append(elem)

    parsed: list[FeedItem] = []
    for idx, entry in enumerate(entries):
        title = _child_text(entry, ("title",))
        link = _child_text(entry, ("link",))
        guid = _child_text(entry, ("guid", "id"))
        summary = _child_text(entry, ("description", "summary", "content"))
        published = _child_text(entry, ("pubDate", "published", "updated"))
        item_id = guid or link or title or f"rss-{idx}"
        url = link or spec.url
        parsed.append(
            FeedItem(
                source=spec.name,
                item_id=item_id,
                title=title or item_id,
                url=url,
                summary=summary[:500],
                published_at=published,
                content_hash=compute_content_hash(title, summary[:500], url),
            )
        )
    return parsed


class AsyncFeedCollector:
    """Bounded-concurrency async HTTP collector for JSON and RSS/Atom sources."""

    def __init__(
        self,
        *,
        concurrency: int = 4,
        timeout_seconds: float = 15.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._concurrency = max(1, concurrency)
        self._timeout = timeout_seconds
        self._transport = transport

    async def collect_all(self, sources: Sequence[SourceSpec]) -> list[SourceFetchResult]:
        semaphore = asyncio.Semaphore(self._concurrency)
        headers = {"User-Agent": "pulse-web-monitor/0.1 (+https://github.com/naura-lab/pulse-web-monitor)"}

        async with httpx.AsyncClient(
            timeout=httpx.Timeout(self._timeout),
            headers=headers,
            follow_redirects=True,
            transport=self._transport,
        ) as client:
            tasks = [self._fetch_one(client, semaphore, src) for src in sources]
            return list(await asyncio.gather(*tasks))

    async def _fetch_one(
        self,
        client: httpx.AsyncClient,
        semaphore: asyncio.Semaphore,
        spec: SourceSpec,
    ) -> SourceFetchResult:
        async with semaphore:
            started = time.perf_counter()
            try:
                resp = await client.get(spec.url)
                latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
            except httpx.HTTPError as exc:
                latency_ms = round((time.perf_counter() - started) * 1000.0, 1)
                return SourceFetchResult(
                    source=spec.name,
                    url=spec.url,
                    ok=False,
                    status_code=0,
                    latency_ms=latency_ms,
                    items=(),
                    error=str(exc),
                )

            if resp.status_code >= 400:
                return SourceFetchResult(
                    source=spec.name,
                    url=spec.url,
                    ok=False,
                    status_code=resp.status_code,
                    latency_ms=latency_ms,
                    items=(),
                    error=f"HTTP {resp.status_code}",
                )

            try:
                if spec.format == "json":
                    items = parse_json_feed(resp.text, spec)
                else:
                    items = parse_rss_or_atom_feed(resp.text, spec)
            except Exception as exc:  # noqa: BLE001
                return SourceFetchResult(
                    source=spec.name,
                    url=spec.url,
                    ok=False,
                    status_code=resp.status_code,
                    latency_ms=latency_ms,
                    items=(),
                    error=f"Parse error: {exc}",
                )

            return SourceFetchResult(
                source=spec.name,
                url=spec.url,
                ok=True,
                status_code=resp.status_code,
                latency_ms=latency_ms,
                items=tuple(items),
            )
