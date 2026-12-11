"""Phase 2.4 focused regression — shared consumer queue, counters, runtime identity."""

from __future__ import annotations

import numpy as np

from app.domain.runtime_identity import runtime_diagnostics
from app.domain.semantic.shared_consumer import SharedSemanticConsumer


def test_runtime_diagnostics_exposes_pid_and_build() -> None:
    d = runtime_diagnostics()
    assert d["pid"] > 0
    assert d["build_id"]
    assert d["authoritative"] is True
    assert d["version"]


def test_shared_consumer_queue_full_records_coverage_gap() -> None:
    class Counters:
        semantic_queue_drops = 0
        semantic_coverage_gaps = 0

    counters = Counters()
    consumer = SharedSemanticConsumer(
        asset_id="a_test",
        camera_id="cam",
        session_id="sess1",
        mock=True,
        max_queue=1,
        counters=counters,
    )
    img = np.zeros((64, 64, 3), dtype=np.uint8)
    assert consumer.submit_frame(
        frame_index=0,
        timestamp_sec=0.0,
        width=64,
        height=64,
        image_bgr=img,
        detections=[],
    )
    ok = consumer.submit_frame(
        frame_index=1,
        timestamp_sec=1.0,
        width=64,
        height=64,
        image_bgr=img,
        detections=[],
    )
    assert ok is False
    assert consumer.coverage_gaps == 1
    assert counters.semantic_queue_drops == 1
    assert counters.semantic_coverage_gaps == 1


def test_shared_pipeline_counters_dict() -> None:
    import sys
    from pathlib import Path

    vision = Path(__file__).resolve().parents[2] / "vision"
    if str(vision) not in sys.path:
        sys.path.insert(0, str(vision))
    from pipeline.shared_frame import SharedPipelineCounters

    c = SharedPipelineCounters()
    c.frames_decoded = 10
    c.yolox_inferences = 5
    d = c.to_dict()
    assert d["frames_decoded"] == 10
    assert d["yolox_inferences"] == 5
    assert d["duplicate_yolox_inferences"] == 0


def test_vector_store_mode_local_by_default(monkeypatch, tmp_path) -> None:
    monkeypatch.delenv("VL_QDRANT_URL", raising=False)
    from app.domain.semantic import vector_store as vs
    from app.core.config import get_settings

    vs.reset_vector_store()
    monkeypatch.setenv("VL_SEMANTIC_DATA_DIR", str(tmp_path / "sem"))
    get_settings.cache_clear()
    store = vs.SemanticVectorStore(path=str(tmp_path / "sem" / "qdrant"))
    assert store.mode == "local"
    assert store.path
    store._client.close()
    get_settings.cache_clear()
