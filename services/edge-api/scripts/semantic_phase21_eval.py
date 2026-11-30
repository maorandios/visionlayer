"""Phase 2.1 hybrid eval: scene baseline vs object+color+rejection."""

from __future__ import annotations

import json
import os
import time
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")
os.environ.setdefault("VL_SEMANTIC_USE_MOCK", "false")

ROOT = Path(__file__).resolve().parents[1]
REPORT = ROOT / "data" / "semantic" / "phase21_eval_report.json"

ASSETS = [
    {
        "id": "vlab_95cd69b5750b",
        "name": "CARS",
        "path": Path(r"C:\VISIONLAYER\data\test-videos\vlab_95cd69b5750b.mp4"),
        "duration_sec": 20.5,
        "fps": 30.0,
        "camera_id": "vcam_6cd664263885",
    },
    {
        "id": "vlab_3a278782bcc3",
        "name": "PEOPLE",
        "path": Path(r"C:\VISIONLAYER\data\test-videos\vlab_3a278782bcc3.mp4"),
        "duration_sec": 13.64,
        "fps": 25.0,
        "camera_id": "vcam_474ce9b08230",
    },
    {
        "id": "vlab_d7ea01bad217",
        "name": "road",
        "path": Path(r"C:\VISIONLAYER\data\test-videos\vlab_d7ea01bad217.mp4"),
        "duration_sec": 18.48,
        "fps": 25.0,
        "camera_id": "vcam_1663dea977a3",
    },
]

QUERIES = [
    {"query": "מכונית אדומה", "mode": "object", "expect_classes": ["car"], "expect_nonzero": None},
    {"query": "Red car", "mode": "object", "expect_classes": ["car"], "expect_nonzero": None},
    {"query": "White car", "mode": "object", "expect_classes": ["car"], "expect_nonzero": True},
    {"query": "אנשים הולכים", "mode": "object", "expect_classes": ["person"], "expect_nonzero": True},
    {"query": "people walking", "mode": "object", "expect_classes": ["person"], "expect_nonzero": True},
    {"query": "כביש ריק", "mode": "scene", "expect_classes": [], "expect_nonzero": True},
    {"query": "עצים עם עלים אדומים", "mode": "scene", "expect_classes": [], "expect_nonzero": None},
    # Absent-target object queries should return zero accepted after class/color filters
    {"query": "אוטובוס כחול", "mode": "object", "expect_classes": ["bus"], "expect_nonzero": False},
    {"query": "Blue bus", "mode": "object", "expect_classes": ["bus"], "expect_nonzero": False},
]


def wait_job(job):
    while job.status in {"pending", "indexing"}:
        time.sleep(0.4)
    return job


def main() -> None:
    import torch
    from app.domain.semantic import indexer as semantic_indexer
    from app.domain.semantic.embeddings import get_embedding_provider, reset_embedding_provider
    from app.domain.semantic.search_service import SemanticSearchService
    from app.domain.semantic.vector_store import get_vector_store, reset_vector_store

    report: dict = {
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "indexing": [],
        "baseline_scene": [],
        "hybrid_object": [],
        "metrics": {},
        "errors": [],
    }

    reset_embedding_provider()
    if torch.cuda.is_available():
        torch.cuda.reset_peak_memory_stats()

    t0 = time.perf_counter()
    provider = get_embedding_provider(execution_provider="cuda", force_reload=True)
    report["metrics"]["model_init_ms"] = round((time.perf_counter() - t0) * 1000, 1)
    report["model"] = provider.device_info()

    for asset in ASSETS:
        if not asset["path"].exists():
            report["errors"].append(f"missing {asset['path']}")
            continue
        print(f"HYBRID INDEX {asset['name']} ...", flush=True)
        t1 = time.perf_counter()
        job = semantic_indexer.start_index_job(
            asset_id=asset["id"],
            camera_id=asset["camera_id"],
            video_path=str(asset["path"]),
            duration_sec=asset["duration_sec"],
            fps=asset["fps"],
            sample_interval_sec=1.0,
            execution_provider="cuda",
            index_mode="hybrid",
            mock=False,
        )
        wait_job(job)
        entry = {**job.to_dict(), "wall_sec": round(time.perf_counter() - t1, 2), "name": asset["name"]}
        report["indexing"].append(entry)
        print(
            f"  -> {job.status} scene={job.stored_embeddings} obj={job.stored_objects} "
            f"det={job.detected_objects} sec={entry['wall_sec']} counts={job.object_counts}",
            flush=True,
        )

    store = get_vector_store()
    report["metrics"]["scene_count"] = store.count_frames()
    report["metrics"]["object_count"] = store.count_objects()
    if torch.cuda.is_available():
        report["metrics"]["peak_vram_mb"] = round(torch.cuda.max_memory_allocated() / 1024 / 1024, 1)

    reset_vector_store()
    store2 = get_vector_store()
    report["metrics"]["scene_after_reopen"] = store2.count_frames()
    report["metrics"]["object_after_reopen"] = store2.count_objects()

    svc = SemanticSearchService(execution_provider="cuda", mock=False)

    for q in QUERIES:
        print(f"SEARCH scene-baseline / hybrid: {q['query']}", flush=True)
        # Baseline A: force scene
        o_scene = svc.search(query=q["query"], limit=10, search_mode="scene")
        # Improved C: auto/object as specified
        o_hyb = svc.search(query=q["query"], limit=10, search_mode=q["mode"])
        scene_entry = {
            **q,
            "approach": "A_scene",
            "n": len(o_scene.results),
            "rejected": o_scene.rejected_count,
            "latency_ms": o_scene.latency_ms,
            "top": [
                {
                    "rank": h.rank,
                    "asset_id": h.asset_id,
                    "class_name": h.class_name,
                    "score": h.score,
                    "t": h.timestamp_sec,
                }
                for h in o_scene.results[:5]
            ],
        }
        hyb_entry = {
            **q,
            "approach": "C_hybrid",
            "n": len(o_hyb.results),
            "rejected": o_hyb.rejected_count,
            "latency_ms": o_hyb.latency_ms,
            "parsed": o_hyb.parsed,
            "empty": o_hyb.empty_message_he,
            "top": [
                {
                    "rank": h.rank,
                    "asset_id": h.asset_id,
                    "class_name": h.class_name,
                    "score": h.score,
                    "t": h.timestamp_sec,
                    "bbox": list(h.bbox_xyxy) if h.bbox_xyxy else None,
                    "color": h.color_decision,
                }
                for h in o_hyb.results[:5]
            ],
            "class_accuracy": None,
        }
        if o_hyb.results and q["expect_classes"]:
            ok = sum(1 for h in o_hyb.results if h.class_name in q["expect_classes"])
            hyb_entry["class_accuracy"] = ok / len(o_hyb.results)
        if q["expect_nonzero"] is True:
            hyb_entry["pass_nonzero"] = len(o_hyb.results) > 0
        elif q["expect_nonzero"] is False:
            hyb_entry["pass_zero"] = len(o_hyb.results) == 0
        report["baseline_scene"].append(scene_entry)
        report["hybrid_object"].append(hyb_entry)
        print(
            f"  scene_n={len(o_scene.results)} hybrid_n={len(o_hyb.results)} "
            f"classes={[h.class_name for h in o_hyb.results[:3]]}",
            flush=True,
        )

    # Critical: people-only corpus must not return cars for red-car object search
    people_only = svc.search(
        query="Red car",
        asset_ids=["vlab_3a278782bcc3"],
        limit=10,
        search_mode="object",
    )
    report["critical_people_only_red_car"] = {
        "n": len(people_only.results),
        "pass_zero": len(people_only.results) == 0,
        "rejected": people_only.rejected_count,
    }

    REPORT.parent.mkdir(parents=True, exist_ok=True)
    REPORT.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"WROTE {REPORT}", flush=True)
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2), flush=True)
    print("people_only_red_car", report["critical_people_only_red_car"], flush=True)


if __name__ == "__main__":
    main()
