"""Isolated analytics load measurements. Never opens the operational database."""

from __future__ import annotations

import asyncio
import json
import os
import statistics
import time
import tracemalloc
from datetime import UTC, datetime, timedelta
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

import app.adapters.models  # noqa: F401
from app.adapters.db import Base
from app.domain.metrics.engine import MetricsContext, MetricsEngine
from app.domain.metrics.evaluate import evaluate_metric
from app.domain.metrics.queries import MetricFilters, summary
from app.domain.spatial import SpatialEvent

OUT = Path(__file__).resolve().parents[1] / "data" / "analytics_1_4_bench.json"


def _event(camera: str, track: int, at: datetime, occurrence: str) -> SpatialEvent:
    return SpatialEvent(
        kind="zone_enter",
        camera_id=camera,
        track_id=track,
        object_class="person",
        confidence=0.9,
        timestamp=at,
        zone_id=f"{camera}-z",
        occurrence_id=occurrence,
    )


async def _run_case(root: Path, cameras: int, dense: bool) -> dict:
    db_path = root / f"bench_{cameras}_{'dense' if dense else 'sparse'}.db"
    for suffix in ("", "-wal", "-shm"):
        stale = Path(str(db_path) + suffix) if suffix else db_path
        if stale.exists():
            stale.unlink()
    url = f"sqlite+aiosqlite:///{db_path.as_posix()}"
    engine = create_async_engine(url)
    async with engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
        await conn.execute(text("PRAGMA journal_mode=WAL"))
    factory = async_sessionmaker(engine, expire_on_commit=False, class_=AsyncSession)
    metrics = MetricsEngine()
    start = datetime(2026, 12, 18, 8, 0, tzinfo=UTC)
    events_per_camera = 40 if dense else 4
    tracemalloc.start()
    t0 = time.perf_counter()
    written = 0
    async with factory() as session:
        for cam_i in range(cameras):
            camera = f"cam{cam_i}"
            batch = []
            for n in range(events_per_camera):
                at = start + timedelta(seconds=n * (2 if dense else 20))
                batch.append(_event(camera, n + 1, at, f"{camera}-{n}"))
            written += await metrics.ingest(session, spatial_events=batch, ctx=MetricsContext())
        await session.commit()
    ingest_s = time.perf_counter() - t0
    current, peak = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    query_times: list[float] = []
    async with factory() as session:
        for _ in range(20):
            q0 = time.perf_counter()
            await summary(
                session,
                MetricFilters(
                    camera_id="cam0",
                    zone_id="cam0-z",
                    start=start,
                    end=start + timedelta(minutes=15),
                ),
            )
            await evaluate_metric(
                session,
                metric_type="zone_entries",
                camera_id="cam0",
                zone_id="cam0-z",
                object_type="person",
                window="last_15m",
                now=start + timedelta(minutes=15),
            )
            query_times.append((time.perf_counter() - q0) * 1000)

    # Concurrent reader while a second ingest batch runs, to observe lock wait.
    lock_wait_ms = 0.0
    async def writer() -> None:
        async with factory() as session:
            await metrics.ingest(
                session,
                spatial_events=[_event("cam0", 999, start + timedelta(minutes=16), "cam0-late")],
                ctx=MetricsContext(),
            )
            await session.commit()

    async def reader() -> None:
        nonlocal lock_wait_ms
        r0 = time.perf_counter()
        async with factory() as session:
            await summary(session, MetricFilters(camera_id="cam0", start=start, end=start + timedelta(hours=1)))
        lock_wait_ms = (time.perf_counter() - r0) * 1000

    await asyncio.gather(writer(), reader())

    # Security-event style insert cost with metrics already present.
    e0 = time.perf_counter()
    async with factory() as session:
        await session.execute(
            text(
                "INSERT INTO events (id, camera_id, type, severity, started_at, state, media_status, payload_json, context_json, revision) "
                "VALUES ('ev-bench', 'cam0', 'zone_enter', 'warning', :ts, 'new', 'none', '{}', '{}', 1)"
            ),
            {"ts": start.isoformat()},
        )
        await session.commit()
    event_ms = (time.perf_counter() - e0) * 1000

    wal = Path(str(db_path) + "-wal")
    wal_bytes = wal.stat().st_size if wal.exists() else 0
    await engine.dispose()
    counts = {}
    import sqlite3

    con = sqlite3.connect(db_path)
    for table in ("metric_samples", "metric_ledger", "metric_coverage_intervals", "metric_dwell_sessions", "metric_occupancy_segments"):
        counts[table] = con.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
    indexes = con.execute("SELECT COUNT(*) FROM sqlite_master WHERE type='index'").fetchone()[0]
    con.close()
    query_times.sort()
    return {
        "cameras": cameras,
        "workload": "dense" if dense else "sparse",
        "events": cameras * events_per_camera,
        "ledger_writes": written,
        "ingest_seconds": round(ingest_s, 3),
        "ingest_events_per_sec": round((cameras * events_per_camera) / ingest_s, 1) if ingest_s else None,
        "query_p50_ms": round(statistics.median(query_times), 2),
        "query_p95_ms": round(query_times[int(len(query_times) * 0.95) - 1], 2),
        "db_bytes": db_path.stat().st_size,
        "wal_bytes": wal_bytes,
        "memory_peak_kb": round(peak / 1024, 1),
        "memory_current_kb": round(current / 1024, 1),
        "concurrent_read_ms": round(lock_wait_ms, 2),
        "event_insert_ms": round(event_ms, 2),
        "rows": counts,
        "indexes": indexes,
    }


async def main() -> None:
    root = Path(__file__).resolve().parents[1] / "data" / "analytics_1_4_bench"
    root.mkdir(parents=True, exist_ok=True)
    results = []
    for cameras in (1, 8, 16, 40):
        for dense in (False, True):
            results.append(await _run_case(root, cameras, dense))
            print(json.dumps(results[-1]), flush=True)
    OUT.write_text(json.dumps(results, indent=2), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    os.chdir(Path(__file__).resolve().parents[1])
    asyncio.run(main())
