"""Lightweight cooperative resource guardrails for semantic background work."""

from __future__ import annotations

import logging
import threading
from dataclasses import dataclass
from typing import Any

logger = logging.getLogger(__name__)

_lock = threading.Lock()
_paused_indexing = False
_last_reason_he: str | None = None
_vram_cache: tuple[float, float | None, float | None] | None = None
_VRAM_CACHE_SEC = 1.0


@dataclass(frozen=True)
class ResourceSnapshot:
    avail_ram_mb: float | None
    ram_percent: float | None
    vram_used_mb: float | None
    vram_total_mb: float | None
    disk_free_gb: float | None
    indexing_allowed: bool
    reason_he: str | None
    search_priority: bool = True


# Configurable thresholds (MB / percent / GB). Override via env for controlled benches only.
import os

MIN_AVAIL_RAM_MB = float(os.environ.get("VL_GUARD_MIN_AVAIL_RAM_MB", "900"))
MAX_RAM_PERCENT = float(os.environ.get("VL_GUARD_MAX_RAM_PERCENT", "93"))
MIN_DISK_FREE_GB = float(os.environ.get("VL_GUARD_MIN_DISK_FREE_GB", "5"))
# Soft VRAM headroom — only applied when measurable
MIN_VRAM_FREE_MB = float(os.environ.get("VL_GUARD_MIN_VRAM_FREE_MB", "400"))


def _nvidia_vram() -> tuple[float | None, float | None]:
    """Return GPU memory from nvidia-smi, cached briefly to avoid process-spawn storms."""
    global _vram_cache
    import time

    now = time.monotonic()
    cached = _vram_cache
    if cached is not None and (now - cached[0]) < _VRAM_CACHE_SEC:
        return cached[1], cached[2]
    try:
        import subprocess

        r = subprocess.check_output(
            [
                "nvidia-smi",
                "--query-gpu=memory.used,memory.total",
                "--format=csv,noheader,nounits",
            ],
            text=True,
            timeout=2,
        ).strip()
        used, total = [x.strip() for x in r.split(",")[:2]]
        pair = (float(used), float(total))
    except Exception:
        pair = (None, None)
    _vram_cache = (now, pair[0], pair[1])
    return pair


def snapshot(*, semantic_root: str | None = None) -> ResourceSnapshot:
    avail_ram = None
    ram_pct = None
    try:
        import psutil

        vm = psutil.virtual_memory()
        avail_ram = float(vm.available) / (1024 * 1024)
        ram_pct = float(vm.percent)
    except Exception:
        pass

    disk_free = None
    try:
        import shutil
        from app.domain.semantic.paths import semantic_root as _root

        path = semantic_root or str(_root())
        usage = shutil.disk_usage(path)
        disk_free = float(usage.free) / (1024**3)
    except Exception:
        pass

    vram_used, vram_total = _nvidia_vram()
    reasons: list[str] = []
    allowed = True
    if avail_ram is not None and avail_ram < MIN_AVAIL_RAM_MB:
        allowed = False
        reasons.append(f"RAM פנוי נמוך ({avail_ram:.0f}MB)")
    if ram_pct is not None and ram_pct >= MAX_RAM_PERCENT:
        allowed = False
        reasons.append(f"ניצול RAM גבוה ({ram_pct:.0f}%)")
    if disk_free is not None and disk_free < MIN_DISK_FREE_GB:
        allowed = False
        reasons.append(f"דיסק פנוי נמוך ({disk_free:.1f}GB)")
    if (
        vram_used is not None
        and vram_total is not None
        and (vram_total - vram_used) < MIN_VRAM_FREE_MB
    ):
        # Soft: pause background indexing only
        allowed = False
        reasons.append(
            f"VRAM פנוי נמוך ({vram_total - vram_used:.0f}MB מתוך {vram_total:.0f})"
        )

    reason = "; ".join(reasons) if reasons else None
    with _lock:
        global _paused_indexing, _last_reason_he
        _paused_indexing = not allowed
        _last_reason_he = reason
    return ResourceSnapshot(
        avail_ram_mb=avail_ram,
        ram_percent=ram_pct,
        vram_used_mb=vram_used,
        vram_total_mb=vram_total,
        disk_free_gb=disk_free,
        indexing_allowed=allowed,
        reason_he=reason,
        search_priority=True,
    )


def indexing_allowed() -> tuple[bool, str | None]:
    snap = snapshot()
    return snap.indexing_allowed, snap.reason_he


def guard_status() -> dict[str, Any]:
    snap = snapshot()
    return {
        "indexing_allowed": snap.indexing_allowed,
        "reason_he": snap.reason_he,
        "avail_ram_mb": None if snap.avail_ram_mb is None else round(snap.avail_ram_mb, 1),
        "ram_percent": snap.ram_percent,
        "vram_used_mb": snap.vram_used_mb,
        "vram_total_mb": snap.vram_total_mb,
        "disk_free_gb": None if snap.disk_free_gb is None else round(snap.disk_free_gb, 2),
        "priority": [
            "rules_detection",
            "required_video",
            "interactive_search",
            "background_indexing",
        ],
        "thresholds": {
            "min_avail_ram_mb": MIN_AVAIL_RAM_MB,
            "max_ram_percent": MAX_RAM_PERCENT,
            "min_disk_free_gb": MIN_DISK_FREE_GB,
            "min_vram_free_mb": MIN_VRAM_FREE_MB,
        },
    }
