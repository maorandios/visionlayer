"""Isolated draft-rule test sessions (Phase 3.3.5C).

A ``RuleTestSession`` evaluates ONE unsaved (draft) rule against the same detections the
production pipeline already received for a camera. It is strictly side-effect free with
respect to production:

* owns a private ``DetectionPipeline`` with fresh ``ZonePresenceTracker``,
  ``LineCrossingTracker``, ``CounterStore`` and ``TrajectoryStore`` (no shared state);
* uses a no-op metrics engine - ``MetricsEngine.ingest`` is never called;
* never creates ``Event`` rows, never touches ``Rule.last_triggered_at``, never broadcasts;
* no extra YOLOX inference - callers feed already-computed detections.

Matches are collected in memory and bounded; the session auto-stops after
``max_duration_seconds`` (default 120).
"""

from __future__ import annotations

import asyncio
import copy
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from app.domain.counters import CounterStore
from app.domain.pipeline.detection_pipeline import DetectionPipeline
from app.domain.rules.engine import RuleSnapshot
from app.domain.rules.tracker import ZonePresenceTracker
from app.domain.spatial.line_tracker import LineCrossingTracker

DRAFT_RULE_ID = "draft_test"
DEFAULT_MAX_DURATION_SECONDS = 120
MAX_COLLECTED_MATCHES = 500


class _NoopMetrics:
    """Stand-in for MetricsEngine: the draft test must never write production metrics."""

    async def ingest(self, *_args: Any, **_kwargs: Any) -> None:
        return None


class RuleTestSession:
    def __init__(
        self,
        *,
        camera_id: str,
        session_factory: Any,
        conditions: dict[str, Any],
        cooldown_seconds: int = 0,
        max_duration_seconds: int | float | None = None,
        name: str = "בדיקת חוק",
        actions: list[dict[str, Any]] | None = None,
    ) -> None:
        self.camera_id = camera_id
        self.session_id = f"rtest_{uuid.uuid4().hex[:12]}"
        cond = copy.deepcopy(dict(conditions))
        cond.setdefault("camera_id", camera_id)
        self.rule = RuleSnapshot(
            id=DRAFT_RULE_ID,
            name=name,
            enabled=True,
            conditions=cond,
            # Engine requires at least one action; nothing is ever executed in test mode.
            actions=list(actions or [{"type": "create_event"}]),
            cooldown_seconds=int(cooldown_seconds or 0),
            last_triggered_at=None,
        )
        self.max_duration_seconds = float(
            max_duration_seconds if max_duration_seconds else DEFAULT_MAX_DURATION_SECONDS
        )
        self.started_at = datetime.now(UTC)
        self.expires_at = self.started_at + timedelta(seconds=self.max_duration_seconds)
        self._deadline_mono = time.monotonic() + self.max_duration_seconds
        self.stopped = False
        self.matches: list[dict[str, Any]] = []
        self.match_overflow = 0
        self._lock = asyncio.Lock()
        # Private pipeline: nothing here is shared with the production DetectionPipeline.
        self.pipeline = DetectionPipeline(
            session_factory,
            tracker=ZonePresenceTracker(),
            line_tracker=LineCrossingTracker(),
            counters=CounterStore(),
            metrics=_NoopMetrics(),  # type: ignore[arg-type]
        )

    # ------------------------------------------------------------------ state
    def is_expired(self) -> bool:
        return time.monotonic() >= self._deadline_mono

    @property
    def active(self) -> bool:
        if self.stopped:
            return False
        if self.is_expired():
            self.stop()  # auto-stop
            return False
        return True

    def stop(self) -> None:
        """Release resources (idempotent). Collected matches stay readable."""
        self.stopped = True
        self.pipeline.tracker = ZonePresenceTracker()
        self.pipeline.line_tracker = LineCrossingTracker()
        self.pipeline.counters = CounterStore()
        self.pipeline._ref_prev.clear()
        self.pipeline._spatial_seen.clear()
        self.pipeline._rule_track_cooldown.clear()

    # ------------------------------------------------------------------ evaluation
    async def evaluate_batch(self, detections: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Run spatial + rule evaluation (same path as ``handle_batch``) without side effects.

        Returns the matches produced by this batch (also appended to ``self.matches``).
        """
        if not self.active or not detections:
            return []
        batch = [dict(d) for d in detections if d.get("camera_id") == self.camera_id]
        if not batch:
            return []
        sink: list[dict[str, Any]] = []
        async with self._lock:
            if self.stopped:
                return []
            await self.pipeline.handle_batch(
                batch,
                once_per_track=False,
                metrics_scope="rule_test",
                allow_stale_expiry=True,
                emit_exit_rules=False,
                rules_override=[self.rule],
                match_sink=sink,
            )
            for m in sink:
                if len(self.matches) >= MAX_COLLECTED_MATCHES:
                    self.match_overflow += 1
                    continue
                self.matches.append(m)
        return sink

    # ------------------------------------------------------------------ reporting
    def status(self) -> dict[str, Any]:
        active = self.active
        return {
            "active": active,
            "session_id": self.session_id,
            "started_at": self.started_at,
            "expires_at": self.expires_at,
            "matches": list(self.matches),
            "match_count": len(self.matches) + self.match_overflow,
        }
