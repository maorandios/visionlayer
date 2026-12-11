#!/usr/bin/env python
"""Migrate VisionLayer's embedded Qdrant Local database to the local Qdrant Server.

Safe by design (see app/domain/semantic/vector_migration.py):
  * verified SHA-256 backup of the Local directory before anything else
  * Local is only READ; it is never modified or deleted
  * nothing is ever deleted on the Server; existing points are skipped / verified
  * ids, vectors and payloads are copied verbatim (no re-embedding, no YOLOX/SigLIP)
  * bounded batches, progress reporting, failure reporting, idempotent re-runs

Typical flow (stop the VisionLayer backend first - Local is exclusive-lock):
  python scripts/migrate_qdrant_local_to_server.py --dry-run
  python scripts/migrate_qdrant_local_to_server.py --activate        # backup + copy + verify + switch
  python scripts/migrate_qdrant_local_to_server.py --verify-only --allow-extra-destination
  python scripts/migrate_qdrant_local_to_server.py --rollback --compare-backup <backup-dir>

Exit codes: 0 ok | 1 error | 2 verification failed | 3 refused (precondition) | 4 backup failed
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

EDGE_API = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(EDGE_API))

from app.domain.semantic.paths import semantic_root  # noqa: E402
from app.domain.semantic.vector_migration import (  # noqa: E402
    EXIT_REFUSED,
    MigrationOptions,
    run_migration,
    run_rollback,
)


def _parse() -> argparse.Namespace:
    root = semantic_root()
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    p.add_argument("--source-path", default=str(root / "qdrant"), help="embedded Local Qdrant directory")
    p.add_argument("--dest-url", default=os.environ.get("VL_QDRANT_URL") or "http://127.0.0.1:6333")
    p.add_argument("--api-key", default=os.environ.get("VL_QDRANT_API_KEY"))
    p.add_argument("--collections", nargs="*", default=None, help="default: all vl_sem_* collections")
    p.add_argument("--batch-size", type=int, default=128)
    p.add_argument("--dry-run", action="store_true", help="inventory + plan only; writes nothing")
    p.add_argument("--verify-only", action="store_true", help="compare source and destination only")
    p.add_argument("--backup-dir", default=None, help="default: <semantic>/qdrant-local-backup-<timestamp>")
    p.add_argument("--skip-backup", action="store_true", help="NOT recommended")
    p.add_argument("--allow-extra-destination", action="store_true",
                   help="tolerate destination points that are not in the source (post-migration writes)")
    p.add_argument("--overwrite-conflicts", action="store_true",
                   help="re-write destination points whose payload differs (default: never overwrite)")
    p.add_argument("--tolerance", type=float, default=1e-5, help="max abs vector difference")
    p.add_argument("--sqlite", default=str(root.parent / "visionlayer.db"), help="app database for reference checks")
    p.add_argument("--semantic-root", default=str(root))
    p.add_argument("--manifest-dir", default=str(root.parent / "migrations"))
    p.add_argument("--activate", action="store_true",
                   help="after successful verification mark Server as the primary runtime store")
    p.add_argument("--activate-only", action="store_true",
                   help="re-verify source vs Server (extra Server points allowed) and ONLY then mark Server as "
                        "the primary runtime store (use after acceptance tests passed)")
    p.add_argument("--allow-remote", action="store_true", help="allow a non-localhost Server (trusted network only)")
    p.add_argument("--rollback", action="store_true",
                   help="configuration rollback to Local; exports Server-only points, deletes nothing")
    p.add_argument("--apply-to-local", action="store_true",
                   help="with --rollback: also copy Server-only points into Local")
    p.add_argument("--compare-backup", default=None, help="with --rollback: backup dir to compare Local against")
    return p.parse_args()


def main() -> int:
    a = _parse()
    if a.activate_only:
        a.verify_only = True
        a.activate = True
        a.allow_extra_destination = True

    def say(msg: str) -> None:
        print(msg, flush=True)

    opts = MigrationOptions(
        source_path=Path(a.source_path),
        dest_url=a.dest_url,
        api_key=a.api_key,
        collections=a.collections,
        batch_size=a.batch_size,
        dry_run=a.dry_run,
        verify_only=a.verify_only,
        backup_dir=Path(a.backup_dir) if a.backup_dir else None,
        skip_backup=a.skip_backup,
        allow_extra_destination=a.allow_extra_destination,
        overwrite_conflicts=a.overwrite_conflicts,
        tolerance=a.tolerance,
        sqlite_path=Path(a.sqlite) if a.sqlite else None,
        semantic_root=Path(a.semantic_root),
        manifest_dir=Path(a.manifest_dir),
        activate=a.activate,
        allow_remote=a.allow_remote,
        progress=say,
    )
    if a.rollback:
        rep = run_rollback(
            opts,
            apply_to_local=a.apply_to_local,
            compare_backup=Path(a.compare_backup) if a.compare_backup else None,
        )
    else:
        if a.dry_run and (a.activate or a.verify_only):
            say("--dry-run cannot be combined with --activate/--verify-only")
            return EXIT_REFUSED
        rep = run_migration(opts)
    summary = {k: rep.get(k) for k in ("mode", "ok", "exit_code", "errors", "activated", "state_file")}
    say("SUMMARY " + json.dumps(summary, ensure_ascii=False))
    out = Path(a.manifest_dir) / "last_report.json"
    try:
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(rep, indent=2, default=str), encoding="utf-8")
        say(f"report written: {out}")
    except Exception as exc:  # noqa: BLE001
        say(f"could not write report: {exc}")
    return int(rep.get("exit_code", 1))


if __name__ == "__main__":
    raise SystemExit(main())
