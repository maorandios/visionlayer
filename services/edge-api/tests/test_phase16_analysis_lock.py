"""Simulation must release the single-analysis lock when finished."""

from __future__ import annotations

import pytest

from app.domain.video_lab import analysis_lock
from app.domain.video_lab import simulation as sim


def test_job_id_has_live_simulation_false_when_empty() -> None:
    assert sim.job_id_has_live_simulation("vjob_missing") is False


@pytest.mark.asyncio
async def test_stale_lock_released_when_no_live_session() -> None:
    analysis_lock.release()
    assert analysis_lock.try_acquire("vjob_stale_lock")
    assert analysis_lock.active_job_id() == "vjob_stale_lock"
    # No live session → considered stale
    assert sim.job_id_has_live_simulation("vjob_stale_lock") is False
    from app.api.video_lab import _release_stale_analysis_lock_if_needed

    await _release_stale_analysis_lock_if_needed()
    assert analysis_lock.active_job_id() is None
