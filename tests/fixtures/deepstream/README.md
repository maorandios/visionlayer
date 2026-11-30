# DeepStream JSONL fixtures (replay only)

Each line is one `DeepStreamFrameMetadata` JSON object.

Coordinates are **full original frame** pixels (left/top/width/height).

`dense_traffic_fragmented_tracks.jsonl` intentionally reappears the same
conceptual vehicle as `object_id` 20 then 31 with a gap — Product Logic must
treat them as **separate** tracks (no merge / ReID). Useful later when
comparing NvDCF identity stability.
