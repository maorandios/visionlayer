"""Stream DeepStream-like frame metadata from JSONL fixtures.

One JSON object per line. Frame order is preserved (file order).
Does not require an MP4. Optional ``source_video_path`` on frames is ignored
by the mapper and reserved for Event Media tests.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any

from adapters.deepstream.models import DeepStreamFrameMetadata

logger = logging.getLogger(__name__)


def iter_deepstream_jsonl(path: Path | str) -> Iterator[DeepStreamFrameMetadata]:
    """Yield frames in file order. Malformed lines are skipped with a warning."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"DeepStream JSONL fixture not found: {file_path}")

    with file_path.open("r", encoding="utf-8") as fh:
        for line_no, line in enumerate(fh, start=1):
            text = line.strip()
            if not text or text.startswith("#"):
                continue
            try:
                raw: Any = json.loads(text)
            except json.JSONDecodeError as exc:
                logger.warning("JSONL line %s: malformed JSON (%s) — skipped", line_no, exc)
                continue
            if not isinstance(raw, dict):
                logger.warning("JSONL line %s: expected object — skipped", line_no)
                continue
            try:
                yield DeepStreamFrameMetadata.from_dict(raw)
            except (KeyError, TypeError, ValueError) as exc:
                logger.warning("JSONL line %s: invalid frame meta (%s) — skipped", line_no, exc)
                continue


class DeepStreamJsonlSource:
    """Finite ordered reader over a DeepStream JSONL fixture."""

    def __init__(self, path: Path | str) -> None:
        self.path = Path(path)
        self._frames: list[DeepStreamFrameMetadata] | None = None

    def load(self) -> list[DeepStreamFrameMetadata]:
        if self._frames is None:
            self._frames = list(iter_deepstream_jsonl(self.path))
        return self._frames

    def __iter__(self) -> Iterator[DeepStreamFrameMetadata]:
        return iter(self.load())

    @property
    def frame_count(self) -> int:
        return len(self.load())
