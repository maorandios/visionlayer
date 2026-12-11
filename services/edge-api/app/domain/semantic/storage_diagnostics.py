"""Accurate semantic / app storage diagnostics (bytes + binary units).

Vector storage is reported per backend:
* Local  - directory scan of the embedded Qdrant path (on-disk bytes).
* Server - Qdrant Server telemetry (logical vector + payload bytes). True volume size is not
  exposed by the Server API and is reported as unavailable; the preserved Local directory is
  never scanned as if it were the active store.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from app.domain.semantic.paths import object_thumbnails_dir, qdrant_path, semantic_root, thumbnails_dir
from app.domain.semantic.vector_store import get_vector_store


def _dir_size(path: Path) -> int:
    if not path.exists():
        return 0
    if path.is_file():
        try:
            return path.stat().st_size
        except OSError:
            return 0
    total = 0
    for p in path.rglob("*"):
        if p.is_file():
            try:
                total += p.stat().st_size
            except OSError:
                pass
    return total


def _fmt(n: int) -> dict[str, Any]:
    return {
        "bytes": int(n),
        "MiB": round(n / (1024**2), 3),
        "MB_decimal": round(n / (1000**2), 3),
    }


def _unavailable(reason: str) -> dict[str, Any]:
    return {"available": False, "bytes": None, "MiB": None, "MB_decimal": None, "reason": reason}


def _server_vector_section(st: Any) -> dict[str, Any]:
    """Qdrant Server storage - from Server telemetry only, never from the old Local directory."""
    rep = st.storage_report()
    per = rep.get("per_collection_bytes") or {}
    # Sum every collection of a kind (an unused mock-model collection must not mask the real one).
    scene_b = sum(v for k, v in per.items() if "_obj_" not in k)
    obj_b = sum(v for k, v in per.items() if "_obj_" in k)
    avail = bool(rep.get("available"))
    return {
        "scene_vector_storage": (
            {**_fmt(scene_b), "available": True}
            if avail
            else _unavailable("server_telemetry_unavailable")
        ),
        "object_vector_storage": (
            {**_fmt(obj_b), "available": True}
            if avail
            else _unavailable("server_telemetry_unavailable")
        ),
        # True volume size is not exposed by the Qdrant API -> explicitly unavailable.
        "qdrant_total": _unavailable("server_disk_usage_not_exposed_by_api"),
        "qdrant_overhead_estimate_bytes": None,
        "collection_breakdown": {k: _fmt(v) for k, v in per.items()},
        "vector_storage_measurement": {
            "source": rep.get("source"),
            "kind": rep.get("kind"),
            "note": rep.get("note"),
            "available": avail,
        },
    }


def build_storage_report(store: Any | None = None) -> dict[str, Any]:
    root = semantic_root()
    coll: dict[str, int] = {}
    st = None
    server_section: dict[str, Any] | None = None
    local_root = qdrant_path()
    try:
        st = store if store is not None else get_vector_store()
        if getattr(st, "mode", "local") == "server":
            server_section = _server_vector_section(st)
        else:
            if getattr(st, "path", None):
                local_root = Path(str(st.path))
            coll = st.collection_storage_bytes()
    except Exception:
        if st is not None and getattr(st, "mode", "local") == "server":
            server_section = {
                "scene_vector_storage": _unavailable("server_unreachable"),
                "object_vector_storage": _unavailable("server_unreachable"),
                "qdrant_total": _unavailable("server_unreachable"),
                "qdrant_overhead_estimate_bytes": None,
                "collection_breakdown": {},
                "vector_storage_measurement": {"source": "qdrant_server_telemetry", "available": False},
            }
        else:
            # Fallback: size collection dirs without opening a second Qdrant lock.
            coll_root = local_root / "collection"
            if coll_root.is_dir():
                for d in coll_root.iterdir():
                    if d.is_dir():
                        coll[d.name] = _dir_size(d)

    scene_thumbs = _dir_size(root / "thumbnails")
    obj_thumbs = _dir_size(root / "object-thumbnails")
    models_b = _dir_size(root / "models")
    # Application DB + event media (best-effort paths)
    edge_data = root.parent  # .../edge-api/data
    db_path = edge_data / "visionlayer.db"
    db_b = _dir_size(db_path)
    wal_b = _dir_size(Path(str(db_path) + "-wal"))
    shm_b = _dir_size(Path(str(db_path) + "-shm"))
    event_media_b = _dir_size(edge_data / "event-media")
    videos_b = _dir_size(Path(r"C:\VISIONLAYER\data\test-videos"))
    yolox_b = _dir_size(Path(r"C:\VISIONLAYER\data\models"))

    report: dict[str, Any] = {"units_note": "MiB = bytes/1024^2; MB_decimal = bytes/1000^2"}
    if server_section is not None:
        legacy_local_b = _dir_size(local_root)
        report.update(server_section)
        # The embedded Local directory is NOT the active store: report it separately.
        report["legacy_local_qdrant_preserved"] = {
            **_fmt(legacy_local_b),
            "path": str(local_root),
            "note": "Preserved rollback copy - not used by the running application.",
        }
        report["semantic_total"] = _fmt(max(0, _dir_size(root) - legacy_local_b))
        report["semantic_total_note"] = (
            "Thumbnails + models + misc; excludes vectors (Server) and the preserved Local DB."
        )
    else:
        scene_b = sum(v for k, v in coll.items() if "_obj_" not in k)
        obj_b = sum(v for k, v in coll.items() if "_obj_" in k)
        qdrant_b = _dir_size(local_root)
        report.update(
            {
                "scene_vector_storage": _fmt(scene_b),
                "object_vector_storage": _fmt(obj_b),
                "qdrant_total": _fmt(qdrant_b),
                "qdrant_overhead_estimate_bytes": max(0, qdrant_b - scene_b - obj_b),
                "semantic_total": _fmt(_dir_size(root)),
                "collection_breakdown": {k: _fmt(v) for k, v in coll.items()},
                "vector_storage_measurement": {
                    "source": "local_directory_scan",
                    "kind": "on_disk_bytes",
                    "available": True,
                },
            }
        )
    report.update(
        {
            "scene_thumbnails": _fmt(scene_thumbs),
            "object_thumbnails": _fmt(obj_thumbs),
            "semantic_models": _fmt(models_b),
            "application_database": _fmt(db_b + wal_b + shm_b),
            "event_media": _fmt(event_media_b),
            "original_videos_test_corpus": _fmt(videos_b),
            "yolox_weights": _fmt(yolox_b),
        }
    )
    return report


def find_orphan_thumbnails(store: Any | None = None) -> dict[str, Any]:
    """Thumbnails whose asset folder has zero vectors (safe report only)."""
    orphans: list[str] = []
    st = store
    if st is None:
        try:
            st = get_vector_store()
        except Exception as exc:
            return {
                "orphan_thumbnail_dirs": [],
                "count": 0,
                "error": str(exc),
                "note_he": "לא ניתן לסרוק יתומים — מסד הווקטורים לא זמין (נעול/כבוי).",
            }
    errors = 0
    for kind, base in (
        ("scene", semantic_root() / "thumbnails"),
        ("object", semantic_root() / "object-thumbnails"),
    ):
        if not base.is_dir():
            continue
        for asset_dir in base.iterdir():
            if not asset_dir.is_dir():
                continue
            aid = asset_dir.name
            try:
                frames = st.count_frames(asset_id=aid)
                objs = st.count_objects(asset_id=aid)
            except Exception:
                errors += 1
                continue
            if frames == 0 and objs == 0:
                orphans.append(f"{kind}:{aid}")
    out: dict[str, Any] = {"orphan_thumbnail_dirs": orphans, "count": len(orphans)}
    if errors:
        out["scan_errors"] = errors
        out["note_he"] = "חלק מהסריקות נכשלו (מסד וקטורים לא זמין) - הדוח חלקי."
    return out


def _reclaim_note_he() -> str:
    try:
        mode = get_vector_store().mode
    except Exception:
        mode = "unknown"
    if mode == "server":
        return (
            "ב-Qdrant Server מחיקת נקודות מסמנת אותן כמחוקות; שחרור דיסק בפועל מתבצע בדחיסה "
            "(optimizer) ואינו מיידי. מחיקת collection שלמה משחררת מקום בצורה מלאה יותר."
        )
    return "לאחר מחיקת וקטורים ב-Qdrant Local ייתכן שגודל הקבצים לא יקטן עד rebuild."


def retention_dry_run(*, older_than_days: int | None = None) -> dict[str, Any]:
    """Report-only retention preview. Automatic deletion remains disabled."""
    return {
        "automatic_retention_enabled": False,
        "older_than_days": older_than_days,
        "message_he": (
            "מדיניות שמירה אוטומטית כבויה כברירת מחדל. "
            "השתמשו ב-DELETE /indexes/{asset_id} למחיקה מפורשת (ללא מחיקת וידאו מקור)."
        ),
        "orphans": find_orphan_thumbnails(),
        "reclaim_note_he": _reclaim_note_he(),
    }


def cleanup_failed_job_artifacts(asset_id: str) -> dict[str, Any]:
    """Remove empty thumbnail dirs for an asset if no vectors remain."""
    store = get_vector_store()
    frames = store.count_frames(asset_id=asset_id)
    objs = store.count_objects(asset_id=asset_id)
    removed = 0
    if frames == 0 and objs == 0:
        for root in (thumbnails_dir(asset_id), object_thumbnails_dir(asset_id)):
            if root.exists():
                for p in root.glob("*.jpg"):
                    try:
                        p.unlink()
                        removed += 1
                    except OSError:
                        pass
                try:
                    root.rmdir()
                except OSError:
                    pass
    return {
        "asset_id": asset_id,
        "vectors_remaining": frames + objs,
        "thumbnails_removed": removed,
    }
