"""Safe, repeatable migration of embedded Qdrant Local collections to a Qdrant Server.

Used by ``services/edge-api/scripts/migrate_qdrant_local_to_server.py``.

Guarantees
* Never deletes or modifies the source Local database.
* Never deletes anything on the destination; destination points are only added (upsert of
  points that are missing) unless ``overwrite_conflicts`` is explicitly requested.
* Point IDs, vectors and payloads are copied verbatim - no re-embedding, no model calls.
* Bounded batches (default 128 points) protect RAM.
* Re-running is safe (idempotent): points already present at the destination are skipped and
  verified instead of rewritten.
"""

from __future__ import annotations

import hashlib
import json
import math
import shutil
import sqlite3
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Callable, Iterator

import numpy as np

from app.domain.semantic.vector_config import (
    PRIMARY_STATE_FILENAME,
    VectorDbConfigError,
    sanitize_url,
    validate_server_url,
)
from app.domain.semantic.vector_store import (
    OBJECT_PAYLOAD_INDEX_FIELDS,
    SCENE_PAYLOAD_INDEX_FIELDS,
)

DEFAULT_COLLECTION_PREFIX = "vl_sem_"
OBJECT_COLLECTION_MARKER = "vl_sem_obj_"

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_VERIFY_FAILED = 2
EXIT_REFUSED = 3
EXIT_BACKUP_FAILED = 4


class MigrationRefused(RuntimeError):
    """A safety precondition failed (nothing was changed)."""


Progress = Callable[[str], None]


def _noop(_msg: str) -> None:
    return None


@dataclass
class MigrationOptions:
    source_path: Path
    dest_url: str
    api_key: str | None = None
    collections: list[str] | None = None  # default: every collection named vl_sem_*
    batch_size: int = 128
    dry_run: bool = False
    verify_only: bool = False
    backup_dir: Path | None = None
    skip_backup: bool = False
    allow_extra_destination: bool = False
    overwrite_conflicts: bool = False
    tolerance: float = 1e-5
    sample_search_checks: int = 20
    sqlite_path: Path | None = None
    semantic_root: Path | None = None
    manifest_dir: Path | None = None
    activate: bool = False
    allow_remote: bool = False
    timeout_sec: int = 60
    progress: Progress = _noop
    # Test injection only: pre-opened destination client (never closed by the migration).
    dest_client: Any = None


@dataclass
class CollectionReport:
    name: str
    kind: str  # scene | object
    vector_size: int = 0
    distance: str = ""
    datatype: str = ""
    source_count: int = 0
    dest_count_before: int | None = None
    dest_count_after: int | None = None
    created: bool = False
    copied: int = 0
    skipped_present: int = 0
    overwritten: int = 0
    failed_batches: list[dict[str, Any]] = field(default_factory=list)
    extras_in_destination: int = 0
    verification: dict[str, Any] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)


# ---------------------------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------------------------
def _sha256(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        while True:
            b = fh.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def dir_manifest(root: Path) -> dict[str, dict[str, Any]]:
    """Relative path -> {size, sha256} for every file under ``root``."""
    out: dict[str, dict[str, Any]] = {}
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root).as_posix()
            out[rel] = {"size": p.stat().st_size, "sha256": _sha256(p)}
    return out


def backup_directory(src: Path, dst: Path, progress: Progress = _noop) -> dict[str, Any]:
    """Copy ``src`` -> ``dst`` and verify every file by size + SHA-256. Never touches ``src``."""
    if dst.exists() and any(dst.iterdir()):
        raise MigrationRefused(f"backup directory already exists and is not empty: {dst}")
    t0 = time.time()
    progress(f"backup: copying {src} -> {dst}")
    shutil.copytree(src, dst, dirs_exist_ok=True)
    src_m = dir_manifest(src)
    dst_m = {k: v for k, v in dir_manifest(dst).items() if k != "BACKUP_MANIFEST.json"}
    mismatches = [k for k in src_m if dst_m.get(k) != src_m[k]]
    missing = [k for k in src_m if k not in dst_m]
    extra = [k for k in dst_m if k not in src_m]
    ok = not mismatches and not missing and not extra
    manifest = {
        "created_at": datetime.now(tz=UTC).isoformat(),
        "source": str(src),
        "backup": str(dst),
        "files": len(src_m),
        "bytes": sum(v["size"] for v in src_m.values()),
        "verified": ok,
        "mismatches": mismatches,
        "missing": missing,
        "extra": extra,
        "seconds": round(time.time() - t0, 2),
        "file_hashes": src_m,
    }
    (dst / "BACKUP_MANIFEST.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    if not ok:
        raise RuntimeError(f"backup verification failed: {mismatches[:5]} missing={missing[:5]}")
    progress(f"backup: verified {manifest['files']} files / {manifest['bytes']} bytes")
    return manifest


def _kind(name: str) -> str:
    return "object" if name.startswith(OBJECT_COLLECTION_MARKER) else "scene"


def _vector_params(info: Any) -> Any:
    vp = info.config.params.vectors
    if isinstance(vp, dict):
        vp = next(iter(vp.values()))
    return vp


def _enum_str(v: Any) -> str:
    return str(getattr(v, "value", v))


def _open_source(path: Path) -> Any:
    from qdrant_client import QdrantClient

    if not path.is_dir():
        raise MigrationRefused(f"source Local database not found: {path}")
    try:
        return QdrantClient(path=str(path))
    except Exception as exc:  # noqa: BLE001 - portalocker lock / corrupt storage
        raise MigrationRefused(
            "cannot open the embedded Local database exclusively "
            f"(is the VisionLayer backend or another process using it? stop it first): {exc}"
        ) from exc


def _open_dest(opts: MigrationOptions) -> Any:
    from qdrant_client import QdrantClient

    if opts.dest_client is not None:  # test injection (e.g. a second embedded client)
        return opts.dest_client
    validate_server_url(opts.dest_url, allow_remote=opts.allow_remote)
    client = QdrantClient(
        url=opts.dest_url,
        api_key=opts.api_key,
        timeout=opts.timeout_sec,
        prefer_grpc=False,
        check_compatibility=False,
    )
    try:
        client.get_collections()
    except Exception as exc:  # noqa: BLE001
        raise MigrationRefused(
            f"Qdrant Server {sanitize_url(opts.dest_url)} is not reachable: {type(exc).__name__}: {exc}"
        ) from exc
    return client


def _scroll_all(
    client: Any, name: str, *, batch: int, with_payload: bool, with_vectors: bool
) -> Iterator[list[Any]]:
    offset = None
    while True:
        points, offset = client.scroll(
            collection_name=name,
            limit=batch,
            offset=offset,
            with_payload=with_payload,
            with_vectors=with_vectors,
        )
        if points:
            yield points
        if offset is None:
            break


def _all_ids(client: Any, name: str, batch: int = 1000) -> set[str]:
    ids: set[str] = set()
    for pts in _scroll_all(client, name, batch=batch, with_payload=False, with_vectors=False):
        ids.update(str(p.id) for p in pts)
    return ids


def _vec(point: Any) -> list[float]:
    v = point.vector
    if isinstance(v, dict):
        v = next(iter(v.values()))
    return list(v)


def _payload_equal(a: Any, b: Any, tol: float = 1e-9) -> bool:
    if isinstance(a, float) or isinstance(b, float):
        try:
            return math.isclose(float(a), float(b), rel_tol=tol, abs_tol=tol)
        except (TypeError, ValueError):
            return False
    if isinstance(a, dict) and isinstance(b, dict):
        return a.keys() == b.keys() and all(_payload_equal(a[k], b[k], tol) for k in a)
    if isinstance(a, (list, tuple)) and isinstance(b, (list, tuple)):
        return len(a) == len(b) and all(_payload_equal(x, y, tol) for x, y in zip(a, b))
    return a == b


def _create_dest_collection(dest: Any, name: str, vp: Any) -> None:
    from qdrant_client.http import models as qm

    kwargs: dict[str, Any] = {"size": int(vp.size), "distance": vp.distance}
    dt = getattr(vp, "datatype", None)
    if dt is not None:
        kwargs["datatype"] = dt
    dest.create_collection(collection_name=name, vectors_config=qm.VectorParams(**kwargs))
    fields = OBJECT_PAYLOAD_INDEX_FIELDS if _kind(name) == "object" else SCENE_PAYLOAD_INDEX_FIELDS
    for f in fields:
        dest.create_payload_index(
            collection_name=name,
            field_name=f,
            field_schema=qm.PayloadSchemaType.KEYWORD,
            wait=True,
        )


def _ensure_payload_indexes(dest: Any, name: str) -> list[str]:
    """Add missing keyword payload indexes (idempotent). Returns the fields created."""
    from qdrant_client.http import models as qm

    info = dest.get_collection(name)
    existing = set((getattr(info, "payload_schema", None) or {}).keys())
    fields = OBJECT_PAYLOAD_INDEX_FIELDS if _kind(name) == "object" else SCENE_PAYLOAD_INDEX_FIELDS
    created = []
    for f in fields:
        if f not in existing:
            dest.create_payload_index(
                collection_name=name,
                field_name=f,
                field_schema=qm.PayloadSchemaType.KEYWORD,
                wait=True,
            )
            created.append(f)
    return created


# ---------------------------------------------------------------------------------------------
# verification
# ---------------------------------------------------------------------------------------------
def verify_collection(
    src: Any,
    dest: Any,
    name: str,
    opts: MigrationOptions,
    rep: CollectionReport,
) -> dict[str, Any]:
    """Compare every source point with the destination (ids, vectors, payloads, search parity)."""
    t0 = time.time()
    src_ids = _all_ids(src, name)
    dest_ids = _all_ids(dest, name)
    missing = sorted(src_ids - dest_ids)
    extras = sorted(dest_ids - src_ids)
    src_count = int(src.count(collection_name=name, exact=True).count)
    dest_count = int(dest.count(collection_name=name, exact=True).count)

    max_vec_diff = 0.0
    vec_mismatch: list[str] = []
    payload_mismatch: list[str] = []
    compared = 0
    asset_counts: dict[str, int] = {}
    class_counts: dict[str, int] = {}
    with_color = 0
    with_bbox = 0
    with_track = 0
    payload_keys: dict[str, int] = {}
    sample_ids: list[str] = []
    for pts in _scroll_all(src, name, batch=opts.batch_size, with_payload=True, with_vectors=True):
        ids = [p.id for p in pts]
        got = {str(r.id): r for r in dest.retrieve(collection_name=name, ids=ids, with_payload=True, with_vectors=True)}
        for p in pts:
            pid = str(p.id)
            pl = p.payload or {}
            asset_counts[str(pl.get("asset_id"))] = asset_counts.get(str(pl.get("asset_id")), 0) + 1
            if pl.get("class_name"):
                class_counts[str(pl["class_name"])] = class_counts.get(str(pl["class_name"]), 0) + 1
            if any(k.startswith("color") for k in pl):
                with_color += 1
            if pl.get("bbox_xyxy"):
                with_bbox += 1
            if pl.get("track_id") is not None:
                with_track += 1
            for k in pl:
                payload_keys[k] = payload_keys.get(k, 0) + 1
            r = got.get(pid)
            if r is None:
                continue
            compared += 1
            diff = float(np.max(np.abs(np.asarray(_vec(p), dtype=np.float64) - np.asarray(_vec(r), dtype=np.float64))))
            max_vec_diff = max(max_vec_diff, diff)
            if diff > opts.tolerance:
                vec_mismatch.append(pid)
            if not _payload_equal(pl, r.payload or {}):
                payload_mismatch.append(pid)
            if len(sample_ids) < opts.sample_search_checks and (compared % 7 == 0 or len(sample_ids) < 3):
                sample_ids.append(pid)

    # Retrieval parity: query the destination and the source with the same stored vectors.
    parity: list[dict[str, Any]] = []
    for pid in sample_ids:
        pt = src.retrieve(collection_name=name, ids=[pid], with_vectors=True)[0]
        q = _vec(pt)
        s_hits = src.query_points(collection_name=name, query=q, limit=10).points
        d_hits = dest.query_points(collection_name=name, query=q, limit=10).points
        s_ids = [str(h.id) for h in s_hits]
        d_ids = [str(h.id) for h in d_hits]
        score_diff = max(
            (abs(float(a.score) - float(b.score)) for a, b in zip(s_hits, d_hits)), default=0.0
        )
        parity.append(
            {
                "query_point": pid,
                "top1_same": bool(s_ids and d_ids and s_ids[0] == d_ids[0]),
                "top10_overlap": len(set(s_ids) & set(d_ids)),
                "same_order": s_ids == d_ids,
                "max_score_diff": score_diff,
            }
        )

    extras_ok = (not extras) or opts.allow_extra_destination
    expected_dest = src_count + (len(extras) if opts.allow_extra_destination else 0)
    counts_ok = dest_count == expected_dest if extras_ok else False
    result = {
        "source_count": src_count,
        "dest_count": dest_count,
        "counts_match": src_count == dest_count if not extras else None,
        "counts_ok": counts_ok,
        "missing_in_destination": len(missing),
        "missing_sample": missing[:10],
        "extras_in_destination": len(extras),
        "extras_allowed": bool(opts.allow_extra_destination),
        "points_compared": compared,
        "max_vector_abs_diff": max_vec_diff,
        "vector_tolerance": opts.tolerance,
        "vector_mismatches": len(vec_mismatch),
        "vector_mismatch_sample": vec_mismatch[:10],
        "payload_mismatches": len(payload_mismatch),
        "payload_mismatch_sample": payload_mismatch[:10],
        "assets": asset_counts,
        "classes": class_counts,
        "points_with_color_metadata": with_color,
        "points_with_bbox": with_bbox,
        "points_with_track_id": with_track,
        "payload_key_coverage": dict(sorted(payload_keys.items())),
        "search_parity": {
            "checked": len(parity),
            "top1_same": sum(1 for x in parity if x["top1_same"]),
            "same_order": sum(1 for x in parity if x["same_order"]),
            "min_top10_overlap": min((x["top10_overlap"] for x in parity), default=None),
            "max_score_diff": max((x["max_score_diff"] for x in parity), default=0.0),
        },
        "seconds": round(time.time() - t0, 2),
    }
    result["ok"] = bool(
        extras_ok
        and not missing
        and counts_ok
        and not vec_mismatch
        and not payload_mismatch
        and compared == src_count
        and (not parity or all(x["top1_same"] for x in parity))
    )
    return result


def verify_app_references(
    src: Any, names: list[str], opts: MigrationOptions
) -> dict[str, Any]:
    """Asset references, SQLite index-state, thumbnails and video files (read-only)."""
    out: dict[str, Any] = {"performed": False}
    if opts.sqlite_path is None and opts.semantic_root is None:
        return out
    out["performed"] = True
    per_asset: dict[str, dict[str, int]] = {}
    thumb_missing = {"scene": 0, "object_crop": 0, "object_frame": 0}
    thumb_checked = {"scene": 0, "object_crop": 0, "object_frame": 0}
    thumb_missing_sample: list[str] = []
    ts_bad = 0
    bbox_bad = 0
    sroot = opts.semantic_root
    for name in names:
        kind = _kind(name)
        for pts in _scroll_all(src, name, batch=opts.batch_size, with_payload=True, with_vectors=False):
            for p in pts:
                pl = p.payload or {}
                aid = str(pl.get("asset_id") or "")
                d = per_asset.setdefault(aid, {"scene": 0, "object": 0})
                d[kind] += 1
                if not isinstance(pl.get("timestamp_ms"), (int, float)) or pl.get("timestamp_ms") < 0:
                    ts_bad += 1
                if kind == "object":
                    bb = pl.get("bbox_xyxy")
                    if not (isinstance(bb, list) and len(bb) == 4 and bb[2] > bb[0] and bb[3] > bb[1]):
                        bbox_bad += 1
                if sroot is None:
                    continue
                if kind == "scene":
                    rel = pl.get("thumbnail_rel")
                    if rel:
                        thumb_checked["scene"] += 1
                        if not (sroot / "thumbnails" / rel).is_file():
                            thumb_missing["scene"] += 1
                            thumb_missing_sample.append(f"scene:{rel}")
                else:
                    rel = pl.get("thumbnail_rel")
                    if rel:
                        thumb_checked["object_crop"] += 1
                        if not (sroot / "object-thumbnails" / rel).is_file():
                            thumb_missing["object_crop"] += 1
                            thumb_missing_sample.append(f"object_crop:{rel}")
                    frel = pl.get("frame_thumbnail_rel")
                    if frel:
                        thumb_checked["object_frame"] += 1
                        if not (
                            (sroot / "thumbnails" / frel).is_file()
                            or (sroot / "object-thumbnails" / frel).is_file()
                        ):
                            thumb_missing["object_frame"] += 1
                            thumb_missing_sample.append(f"object_frame:{frel}")
    out["assets_in_vectors"] = {k: v for k, v in sorted(per_asset.items())}
    out["timestamp_invalid"] = ts_bad
    out["object_bbox_invalid"] = bbox_bad
    out["thumbnails_checked"] = thumb_checked
    out["thumbnails_missing"] = thumb_missing
    out["thumbnails_missing_sample"] = thumb_missing_sample[:10]

    if opts.sqlite_path is not None and opts.sqlite_path.is_file():
        uri = f"file:{opts.sqlite_path.as_posix()}?mode=ro"
        con = sqlite3.connect(uri, uri=True)
        try:
            con.row_factory = sqlite3.Row
            assets = {r["id"]: dict(r) for r in con.execute("SELECT id, stored_path FROM video_lab_assets")}
            states = {
                r["asset_id"]: dict(r)
                for r in con.execute(
                    "SELECT asset_id, status, indexed_frames, indexed_objects FROM semantic_index_states"
                )
            }
        finally:
            con.close()
        out["sqlite"] = {
            "assets_total": len(assets),
            "index_states_total": len(states),
            "assets_missing_in_sqlite": sorted(a for a in per_asset if a and a not in assets),
            "video_files_missing": sorted(
                a for a in per_asset if a in assets and not Path(assets[a]["stored_path"]).is_file()
            ),
            "index_state_count_mismatch": [],
            "index_state_without_vectors": sorted(
                a for a, s in states.items() if a not in per_asset and (s["indexed_frames"] or s["indexed_objects"])
            ),
        }
        for aid, c in per_asset.items():
            st = states.get(aid)
            if st is None:
                continue
            if int(st["indexed_frames"] or 0) != c["scene"] or int(st["indexed_objects"] or 0) != c["object"]:
                out["sqlite"]["index_state_count_mismatch"].append(
                    {
                        "asset_id": aid,
                        "sqlite_frames": st["indexed_frames"],
                        "sqlite_objects": st["indexed_objects"],
                        "vector_scene": c["scene"],
                        "vector_object": c["object"],
                    }
                )
    sq = out.get("sqlite") or {}
    out["ok"] = bool(
        out["timestamp_invalid"] == 0
        and out["object_bbox_invalid"] == 0
        and sum(thumb_missing.values()) == 0
        and not sq.get("assets_missing_in_sqlite")
        and not sq.get("video_files_missing")
    )
    return out


# ---------------------------------------------------------------------------------------------
# migration
# ---------------------------------------------------------------------------------------------
def _select_collections(src: Any, opts: MigrationOptions) -> list[str]:
    names = sorted(c.name for c in src.get_collections().collections)
    if opts.collections:
        unknown = [c for c in opts.collections if c not in names]
        if unknown:
            raise MigrationRefused(f"requested collections not found in source: {unknown}")
        return list(opts.collections)
    return [n for n in names if n.startswith(DEFAULT_COLLECTION_PREFIX)]


def run_migration(opts: MigrationOptions) -> dict[str, Any]:
    """Run (or dry-run / verify) the Local -> Server migration. Returns the full report."""
    log = opts.progress
    started = time.time()
    report: dict[str, Any] = {
        "tool": "migrate_qdrant_local_to_server",
        "started_at": datetime.now(tz=UTC).isoformat(),
        "mode": "dry-run" if opts.dry_run else ("verify-only" if opts.verify_only else "migrate"),
        "source": {"path": str(opts.source_path)},
        "destination": {"url": sanitize_url(opts.dest_url), "api_key_configured": bool(opts.api_key)},
        "options": {
            "batch_size": opts.batch_size,
            "tolerance": opts.tolerance,
            "allow_extra_destination": opts.allow_extra_destination,
            "overwrite_conflicts": opts.overwrite_conflicts,
        },
        "backup": None,
        "collections": [],
        "app_references": None,
        "ok": False,
        "exit_code": EXIT_ERROR,
        "errors": [],
    }
    src = dest = None
    try:
        if opts.dest_client is None:
            validate_server_url(opts.dest_url, allow_remote=opts.allow_remote)

        # 1) verified backup BEFORE opening the source (never modifies the source)
        writes = not opts.dry_run and not opts.verify_only
        if writes and not opts.skip_backup:
            if opts.backup_dir is None:
                stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
                opts.backup_dir = opts.source_path.parent / f"qdrant-local-backup-{stamp}"
            try:
                report["backup"] = backup_directory(opts.source_path, opts.backup_dir, log)
                report["backup"].pop("file_hashes", None)
            except MigrationRefused:
                raise
            except Exception as exc:  # noqa: BLE001
                report["errors"].append(f"backup failed: {exc}")
                report["exit_code"] = EXIT_BACKUP_FAILED
                return report
        elif writes:
            report["backup"] = {"skipped": True}

        # 2) exclusive access to the embedded source (fails if another process holds the lock)
        src = _open_source(opts.source_path)
        log("source: opened Local database exclusively")
        names = _select_collections(src, opts)
        log(f"source: collections to migrate: {names}")
        dest = _open_dest(opts)
        dest_names = {c.name for c in dest.get_collections().collections}

        all_ok = True
        for name in names:
            info = src.get_collection(name)
            vp = _vector_params(info)
            cr = CollectionReport(
                name=name,
                kind=_kind(name),
                vector_size=int(vp.size),
                distance=_enum_str(vp.distance),
                datatype=_enum_str(getattr(vp, "datatype", None) or "float32"),
                source_count=int(src.count(collection_name=name, exact=True).count),
            )
            log(f"[{name}] source points={cr.source_count} dim={cr.vector_size} {cr.distance}")
            dest_ids: set[str] = set()
            exists = name in dest_names
            if exists:
                dinfo = dest.get_collection(name)
                dvp = _vector_params(dinfo)
                if int(dvp.size) != cr.vector_size or _enum_str(dvp.distance) != cr.distance:
                    raise MigrationRefused(
                        f"[{name}] destination collection has incompatible schema "
                        f"(dim={dvp.size}, distance={_enum_str(dvp.distance)}) - refusing to overwrite"
                    )
                cr.dest_count_before = int(dest.count(collection_name=name, exact=True).count)
                dest_ids = _all_ids(dest, name)
                src_ids_all = _all_ids(src, name)
                extras = dest_ids - src_ids_all
                cr.extras_in_destination = len(extras)
                if extras and not opts.allow_extra_destination:
                    raise MigrationRefused(
                        f"[{name}] destination already contains {len(extras)} point(s) that are not in "
                        "the source (new writes after switching?). Re-run with "
                        "--allow-extra-destination to proceed/verify without touching them."
                    )
                if cr.dest_count_before:
                    cr.notes.append(f"destination already has {cr.dest_count_before} points (idempotent re-run)")
            else:
                cr.dest_count_before = None
                if opts.verify_only:
                    raise MigrationRefused(f"[{name}] --verify-only: collection does not exist on the destination")

            if opts.dry_run:
                to_copy = cr.source_count - len(dest_ids & _all_ids(src, name)) if exists else cr.source_count
                cr.notes.append(
                    f"dry-run: would {'reuse' if exists else 'create'} collection and copy {to_copy} point(s)"
                )
                report["collections"].append(cr.__dict__)
                continue

            if not opts.verify_only:
                if not exists:
                    _create_dest_collection(dest, name, vp)
                    cr.created = True
                    log(f"[{name}] destination collection created")
                else:
                    created_idx = _ensure_payload_indexes(dest, name)
                    if created_idx:
                        cr.notes.append(f"payload indexes added: {created_idx}")
                copied = 0
                t_copy = time.time()
                from qdrant_client.http import models as qm

                for pts in _scroll_all(
                    src, name, batch=opts.batch_size, with_payload=True, with_vectors=True
                ):
                    fresh = [p for p in pts if str(p.id) not in dest_ids]
                    present = [p for p in pts if str(p.id) in dest_ids]
                    cr.skipped_present += len(present)
                    to_write = list(fresh)
                    if opts.overwrite_conflicts and present:
                        ids = [p.id for p in present]
                        got = {str(r.id): r for r in dest.retrieve(collection_name=name, ids=ids, with_payload=True, with_vectors=True)}
                        for p in present:
                            r = got.get(str(p.id))
                            if r is None or not _payload_equal(p.payload or {}, r.payload or {}):
                                to_write.append(p)
                                cr.overwritten += 1
                    if not to_write:
                        continue
                    batch = [
                        qm.PointStruct(id=p.id, vector=_vec(p), payload=p.payload or {}) for p in to_write
                    ]
                    for attempt in (1, 2, 3):
                        try:
                            dest.upsert(collection_name=name, points=batch, wait=True)
                            cr.copied += len(batch)
                            break
                        except Exception as exc:  # noqa: BLE001
                            if attempt == 3:
                                cr.failed_batches.append(
                                    {
                                        "ids": [str(p.id) for p in to_write][:5],
                                        "size": len(batch),
                                        "error": f"{type(exc).__name__}: {str(exc)[:200]}",
                                    }
                                )
                            else:
                                time.sleep(0.5 * attempt)
                    copied += len(pts)
                    if copied % (opts.batch_size * 4) < opts.batch_size or copied >= cr.source_count:
                        rate = copied / max(time.time() - t_copy, 1e-6)
                        log(f"[{name}] progress {copied}/{cr.source_count} ({rate:.0f} pts/s)")
                if cr.failed_batches:
                    cr.notes.append(f"{len(cr.failed_batches)} batch(es) failed - re-run is safe")

            # verification (always after copy; the only action in --verify-only)
            cr.dest_count_after = int(dest.count(collection_name=name, exact=True).count)
            cr.verification = verify_collection(src, dest, name, opts, cr)
            ok = bool(cr.verification["ok"]) and not cr.failed_batches
            all_ok = all_ok and ok
            log(
                f"[{name}] verify: ok={ok} src={cr.verification['source_count']} "
                f"dest={cr.verification['dest_count']} vec_max_diff={cr.verification['max_vector_abs_diff']:.2e} "
                f"payload_mismatch={cr.verification['payload_mismatches']}"
            )
            report["collections"].append(cr.__dict__)

        if not opts.dry_run:
            report["app_references"] = verify_app_references(src, names, opts)
            log(f"app references ok={report['app_references'].get('ok')}")
            all_ok = all_ok and bool(report["app_references"].get("ok", True))
        report["ok"] = all_ok if not opts.dry_run else True
        report["exit_code"] = EXIT_OK if report["ok"] else EXIT_VERIFY_FAILED

        if opts.activate and report["ok"] and not opts.dry_run:
            if opts.semantic_root is None:
                raise MigrationRefused("--activate requires the semantic data root")
            state = {
                "primary": "server",
                "url": opts.dest_url,
                "migrated_at": datetime.now(tz=UTC).isoformat(),
                "previous_primary": "local",
                "local_preserved_path": str(opts.source_path),
                "backup_path": str(opts.backup_dir) if opts.backup_dir else None,
                "collections": {c["name"]: c["verification"].get("source_count") for c in report["collections"]},
                "note": "Local database preserved untouched for rollback. Remove only on explicit user approval.",
            }
            p = opts.semantic_root / PRIMARY_STATE_FILENAME
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(p)
            report["activated"] = str(p)
            log(f"activated: wrote {p}")
        return report
    except MigrationRefused as exc:
        report["errors"].append(str(exc))
        report["exit_code"] = EXIT_REFUSED
        return report
    except Exception as exc:  # noqa: BLE001
        report["errors"].append(f"{type(exc).__name__}: {exc}")
        report["exit_code"] = EXIT_ERROR
        return report
    finally:
        report["finished_at"] = datetime.now(tz=UTC).isoformat()
        report["seconds"] = round(time.time() - started, 2)
        for c in (src, None if opts.dest_client is not None else dest):
            try:
                if c is not None:
                    c.close()
            except Exception:
                pass
        if opts.manifest_dir is not None:
            try:
                opts.manifest_dir.mkdir(parents=True, exist_ok=True)
                stamp = datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
                (opts.manifest_dir / f"migration_{report['mode']}_{stamp}.json").write_text(
                    json.dumps(report, indent=2, default=str), encoding="utf-8"
                )
            except Exception:
                pass


# ---------------------------------------------------------------------------------------------
# rollback
# ---------------------------------------------------------------------------------------------
def run_rollback(
    opts: MigrationOptions,
    *,
    apply_to_local: bool = False,
    export_dir: Path | None = None,
    compare_backup: Path | None = None,
) -> dict[str, Any]:
    """Configuration rollback to Local that never discards data written to the Server.

    1. verifies the preserved Local DB is unchanged (SHA-256 vs backup, when given)
    2. finds Server-only points (written after migration) and exports them (JSONL) - read-only
    3. optionally copies them into Local (``apply_to_local``) so Local becomes complete
    4. writes the primary-state file (primary=local). The Server is left untouched.
    """
    log = opts.progress
    report: dict[str, Any] = {
        "tool": "migrate_qdrant_local_to_server --rollback",
        "started_at": datetime.now(tz=UTC).isoformat(),
        "local_unchanged_vs_backup": None,
        "collections": [],
        "server_only_points_total": 0,
        "exported_to": None,
        "applied_to_local": 0,
        "ok": False,
        "exit_code": EXIT_ERROR,
        "errors": [],
    }
    src = dest = None
    try:
        if compare_backup is not None:
            bm = json.loads((compare_backup / "BACKUP_MANIFEST.json").read_text(encoding="utf-8"))["file_hashes"]
            cur = dir_manifest(opts.source_path)
            # The embedded client may touch its lock file when opened; ignore it.
            diff = [k for k in bm if k != ".lock" and cur.get(k) != bm[k]]
            report["local_unchanged_vs_backup"] = not diff
            report["local_changed_files"] = diff[:10]
            log(f"rollback: local unchanged vs backup = {not diff}")
        src = _open_source(opts.source_path)
        dest = _open_dest(opts)
        dest_names = {c.name for c in dest.get_collections().collections}
        names = _select_collections(src, opts)
        export_dir = export_dir or (opts.manifest_dir or opts.source_path.parent) / (
            "rollback_export_" + datetime.now(tz=UTC).strftime("%Y%m%d-%H%M%S")
        )
        from qdrant_client.http import models as qm

        for name in names:
            cr = {"name": name, "source_count": int(src.count(collection_name=name, exact=True).count)}
            if name not in dest_names:
                cr["server_only"] = 0
                cr["note"] = "collection absent on server"
                report["collections"].append(cr)
                continue
            src_ids = _all_ids(src, name)
            dest_only = sorted(_all_ids(dest, name) - src_ids)
            cr["server_only"] = len(dest_only)
            report["server_only_points_total"] += len(dest_only)
            if dest_only:
                export_dir.mkdir(parents=True, exist_ok=True)
                out_path = export_dir / f"{name}.jsonl"
                with out_path.open("w", encoding="utf-8") as fh:
                    for i in range(0, len(dest_only), opts.batch_size):
                        ids = dest_only[i : i + opts.batch_size]
                        for r in dest.retrieve(collection_name=name, ids=ids, with_payload=True, with_vectors=True):
                            fh.write(json.dumps({"id": str(r.id), "vector": _vec(r), "payload": r.payload}) + "\n")
                            if apply_to_local:
                                src.upsert(
                                    collection_name=name,
                                    points=[qm.PointStruct(id=r.id, vector=_vec(r), payload=r.payload or {})],
                                    wait=True,
                                )
                                report["applied_to_local"] += 1
                cr["exported_to"] = str(out_path)
                report["exported_to"] = str(export_dir)
            report["collections"].append(cr)
            log(f"rollback [{name}] server-only points: {len(dest_only)}")
        if opts.semantic_root is not None:
            state = {
                "primary": "local",
                "previous_primary": "server",
                "rollback_at": datetime.now(tz=UTC).isoformat(),
                "server_only_points_exported": report["server_only_points_total"],
                "applied_to_local": report["applied_to_local"],
                "exported_to": report["exported_to"],
                "note": "Server data was NOT deleted. Re-run migration with --allow-extra-destination to return.",
            }
            p = opts.semantic_root / PRIMARY_STATE_FILENAME
            tmp = p.with_suffix(".json.tmp")
            tmp.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(p)
            report["state_file"] = str(p)
        report["ok"] = report["local_unchanged_vs_backup"] in (None, True)
        report["exit_code"] = EXIT_OK if report["ok"] else EXIT_VERIFY_FAILED
        return report
    except MigrationRefused as exc:
        report["errors"].append(str(exc))
        report["exit_code"] = EXIT_REFUSED
        return report
    except Exception as exc:  # noqa: BLE001
        report["errors"].append(f"{type(exc).__name__}: {exc}")
        return report
    finally:
        report["finished_at"] = datetime.now(tz=UTC).isoformat()
        for c in (src, None if opts.dest_client is not None else dest):
            try:
                if c is not None:
                    c.close()
            except Exception:
                pass


__all__ = [
    "EXIT_BACKUP_FAILED",
    "EXIT_ERROR",
    "EXIT_OK",
    "EXIT_REFUSED",
    "EXIT_VERIFY_FAILED",
    "MigrationOptions",
    "MigrationRefused",
    "VectorDbConfigError",
    "backup_directory",
    "dir_manifest",
    "run_migration",
    "run_rollback",
    "verify_app_references",
    "verify_collection",
]
