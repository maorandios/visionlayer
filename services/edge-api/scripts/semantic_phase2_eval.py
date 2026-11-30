"""Phase 2 real SigLIP2 index + Hebrew/English retrieval evaluation.

Runs offline after model cache is provisioned. Writes JSON report under data/semantic/.
"""
from __future__ import annotations

import json
import os
import time
import traceback
from pathlib import Path

os.environ.setdefault("PYTHONIOENCODING", "utf-8")

# Keep YOLOX and semantic from fighting VRAM during this script
os.environ.setdefault("VL_SEMANTIC_USE_MOCK", "false")

ROOT = Path(__file__).resolve().parents[1]
REPORT_PATH = ROOT / "data" / "semantic" / "phase2_eval_report.json"

ASSETS = [
    {
        "id": "vlab_95cd69b5750b",
        "name": "CARS.mp4 / מכוניות",
        "path": Path(r"C:\VISIONLAYER\data\test-videos\vlab_95cd69b5750b.mp4"),
        "duration_sec": 20.5,
        "fps": 30.0,
        "camera_id": "vcam_6cd664263885",
    },
    {
        "id": "vlab_3a278782bcc3",
        "name": "PEOPLE.mp4",
        "path": Path(r"C:\VISIONLAYER\data\test-videos\vlab_3a278782bcc3.mp4"),
        "duration_sec": 13.64,
        "fps": 25.0,
        "camera_id": "vcam_474ce9b08230",
    },
    {
        "id": "vlab_d7ea01bad217",
        "name": "כביש ראשי",
        "path": Path(r"C:\VISIONLAYER\data\test-videos\vlab_d7ea01bad217.mp4"),
        "duration_sec": 18.48,
        "fps": 25.0,
        "camera_id": "vcam_1663dea977a3",
    },
]

# Expected relevant asset IDs (manual labels for this corpus).
QUERIES = [
    {
        "query": "רכב לבן נוסע בכביש",
        "lang": "he",
        "relevant_assets": ["vlab_95cd69b5750b", "vlab_d7ea01bad217"],
        "notes": "cars / road scenes",
    },
    {
        "query": "White car on a road",
        "lang": "en",
        "relevant_assets": ["vlab_95cd69b5750b", "vlab_d7ea01bad217"],
        "notes": "EN parallel of Hebrew car query",
    },
    {
        "query": "אנשים הולכים",
        "lang": "he",
        "relevant_assets": ["vlab_3a278782bcc3"],
        "notes": "people walking",
    },
    {
        "query": "people walking",
        "lang": "en",
        "relevant_assets": ["vlab_3a278782bcc3"],
        "notes": "EN people",
    },
    {
        "query": "משאית אדומה",
        "lang": "he",
        "relevant_assets": [],
        "notes": "likely absent — check false high ranks",
    },
    {
        "query": "Red truck",
        "lang": "en",
        "relevant_assets": [],
        "notes": "likely absent",
    },
    {
        "query": "כביש ריק",
        "lang": "he",
        "relevant_assets": ["vlab_d7ea01bad217", "vlab_95cd69b5750b"],
        "notes": "empty/road-ish",
    },
    {
        "query": "Empty road",
        "lang": "en",
        "relevant_assets": ["vlab_d7ea01bad217", "vlab_95cd69b5750b"],
        "notes": "EN empty road",
    },
    {
        "query": "אופניים על המדרכה",
        "lang": "he",
        "relevant_assets": [],
        "notes": "absent bicycle",
    },
    {
        "query": "דלת אדומה",
        "lang": "he",
        "relevant_assets": [],
        "notes": "absent red door",
    },
]


def main() -> None:
    import torch
    from app.domain.semantic.embeddings import get_embedding_provider, reset_embedding_provider
    from app.domain.semantic import indexer as semantic_indexer
    from app.domain.semantic.search_service import SemanticSearchService
    from app.domain.semantic.vector_store import get_vector_store
    from app.domain.semantic.paths import semantic_root

    report: dict = {
        "started_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "gpu": torch.cuda.get_device_name(0) if torch.cuda.is_available() else None,
        "cuda_available": bool(torch.cuda.is_available()),
        "indexing": [],
        "search": [],
        "metrics": {},
        "errors": [],
    }

    reset_embedding_provider()
    torch.cuda.reset_peak_memory_stats() if torch.cuda.is_available() else None

    t_init0 = time.perf_counter()
    provider = get_embedding_provider(execution_provider="cuda", force_reload=True)
    init_ms = (time.perf_counter() - t_init0) * 1000
    info = provider.device_info()
    report["model"] = info
    report["metrics"]["model_init_ms"] = round(init_ms, 1)

    # Warm microbench
    import numpy as np

    img = np.random.randint(0, 255, (720, 1280, 3), dtype=np.uint8)
    t1 = time.perf_counter()
    provider.embed_images([img])
    report["metrics"]["image_embed_ms_single"] = round((time.perf_counter() - t1) * 1000, 2)
    t2 = time.perf_counter()
    provider.embed_texts(["white car on a road"])
    report["metrics"]["text_embed_ms_single"] = round((time.perf_counter() - t2) * 1000, 2)

    # Index assets synchronously via job thread + wait
    for asset in ASSETS:
        if not asset["path"].exists():
            report["errors"].append(f"missing video {asset['path']}")
            continue
        print(f"INDEX {asset['name']} ...", flush=True)
        t0 = time.perf_counter()
        job = semantic_indexer.start_index_job(
            asset_id=asset["id"],
            camera_id=asset["camera_id"],
            video_path=str(asset["path"]),
            duration_sec=asset["duration_sec"],
            fps=asset["fps"],
            sample_interval_sec=1.0,
            execution_provider="cuda",
            mock=False,
        )
        while job.status in {"pending", "indexing"}:
            time.sleep(0.4)
        elapsed = time.perf_counter() - t0
        entry = {
            **job.to_dict(),
            "wall_sec": round(elapsed, 2),
            "video_name": asset["name"],
            "video_path": str(asset["path"]),
        }
        report["indexing"].append(entry)
        print(
            f"  -> {job.status} frames={job.stored_embeddings} "
            f"sec={elapsed:.1f} eps={job.embeddings_per_sec:.2f}",
            flush=True,
        )

    if torch.cuda.is_available():
        report["metrics"]["peak_vram_mb_after_index"] = round(
            torch.cuda.max_memory_allocated() / 1024 / 1024, 1
        )
        report["metrics"]["alloc_vram_mb"] = round(
            torch.cuda.memory_allocated() / 1024 / 1024, 1
        )

    store = get_vector_store()
    report["metrics"]["indexed_frame_count"] = store.count_frames()
    report["metrics"]["vector_storage_bytes"] = store.storage_size_bytes()
    report["metrics"]["semantic_root"] = str(semantic_root())

    # Persistence check: reopen store
    from app.domain.semantic.vector_store import reset_vector_store

    reset_vector_store()
    store2 = get_vector_store()
    report["metrics"]["frames_after_store_reopen"] = store2.count_frames()

    svc = SemanticSearchService(execution_provider="cuda", mock=False)
    ranks_first_relevant: list[float] = []
    precision_at_5: list[float] = []
    recall_at_10: list[float] = []

    for q in QUERIES:
        print(f"SEARCH {q['lang']}: {q['query']}", flush=True)
        t0 = time.perf_counter()
        try:
            hits = svc.search(query=q["query"], limit=10, dedup_window_sec=2.0)
            latency = (time.perf_counter() - t0) * 1000
            top = [
                {
                    "rank": h.rank,
                    "asset_id": h.asset_id,
                    "timestamp_sec": h.timestamp_sec,
                    "score": h.score,
                    "thumbnail_rel": h.thumbnail_rel,
                }
                for h in hits
            ]
            relevant = set(q["relevant_assets"])
            first_rel = None
            for h in hits:
                if h.asset_id in relevant:
                    first_rel = h.rank
                    break
            top5_assets = {h.asset_id for h in hits[:5]}
            top10_assets = {h.asset_id for h in hits[:10]}
            p5 = (
                len(top5_assets & relevant) / min(5, max(1, len(relevant)))
                if relevant
                else None
            )
            # For absent queries, track whether anything ranked with high score
            r10 = (
                len(top10_assets & relevant) / max(1, len(relevant)) if relevant else None
            )
            if first_rel is not None:
                ranks_first_relevant.append(1.0 / first_rel)
            elif relevant:
                ranks_first_relevant.append(0.0)
            if p5 is not None:
                precision_at_5.append(p5)
            if r10 is not None:
                recall_at_10.append(r10)
            entry = {
                **q,
                "latency_ms": round(latency, 1),
                "first_relevant_rank": first_rel,
                "precision_at_5_proxy": p5,
                "recall_at_10_proxy": r10,
                "top_results": top,
                "top_score": top[0]["score"] if top else None,
            }
            report["search"].append(entry)
            print(
                f"  -> first_rel={first_rel} latency={latency:.0f}ms "
                f"top={top[0]['asset_id'] if top else None} score={top[0]['score'] if top else None}",
                flush=True,
            )
        except Exception as exc:
            report["errors"].append({"query": q["query"], "error": str(exc), "tb": traceback.format_exc()})
            print(f"  FAIL {exc}", flush=True)

    report["metrics"]["mrr"] = (
        round(sum(ranks_first_relevant) / len(ranks_first_relevant), 3)
        if ranks_first_relevant
        else None
    )
    report["metrics"]["mean_precision_at_5_proxy"] = (
        round(sum(precision_at_5) / len(precision_at_5), 3) if precision_at_5 else None
    )
    report["metrics"]["mean_recall_at_10_proxy"] = (
        round(sum(recall_at_10) / len(recall_at_10), 3) if recall_at_10 else None
    )
    report["metrics"]["search_provider"] = svc._get_provider().device_info()
    report["finished_at"] = time.strftime("%Y-%m-%dT%H:%M:%S")

    REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
    REPORT_PATH.write_text(json.dumps(report, ensure_ascii=False, indent=2), encoding="utf-8")
    print(f"WROTE {REPORT_PATH}", flush=True)
    print(json.dumps(report["metrics"], ensure_ascii=False, indent=2), flush=True)


if __name__ == "__main__":
    main()
