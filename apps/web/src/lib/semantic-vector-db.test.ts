import { describe, expect, it } from "vitest";
import { describeVectorDb } from "@/lib/semantic-vector-db";
import type { SemanticStatus } from "@/lib/types-semantic";

const base: SemanticStatus = {
  feature_enabled: true,
  model: {},
  index_config_version: "sem-v1",
  allowed_sample_intervals_sec: [1],
  allowed_result_limits: [10],
  vector_storage_bytes: 5 * 1024 * 1024,
  indexed_frame_count: 54,
  indexed_object_count: 892,
  indexed_video_count: 3,
  asset_count: 6,
  semantic_data_dir: "x",
};

describe("describeVectorDb", () => {
  it("labels a connected Qdrant Server with logical storage", () => {
    const s = describeVectorDb({
      ...base,
      vector_db: {
        mode: "server",
        connected: true,
        connection_latency_ms: 4.26,
        last_error: null,
        scene_vectors: 54,
        object_vectors: 892,
      },
    });
    expect(s.modeLabel).toBe("Qdrant Server");
    expect(s.connectionLabel).toContain("מחובר");
    expect(s.connectionLabel).toContain("4.3 ms");
    expect(s.sceneVectors).toBe(54);
    expect(s.objectVectors).toBe(892);
    expect(s.storageLabel).toContain("לוגי");
    expect(s.errorText).toBeNull();
  });

  it("reports Local with on-disk storage", () => {
    const s = describeVectorDb({
      ...base,
      vector_db: {
        mode: "local",
        connected: true,
        connection_latency_ms: 1,
        last_error: null,
        scene_vectors: 1,
        object_vectors: 2,
      },
    });
    expect(s.modeLabel).toBe("Qdrant Local");
    expect(s.storageLabel).toContain("דיסק");
  });

  it("never fabricates storage when unavailable and surfaces the actionable error", () => {
    const s = describeVectorDb({
      ...base,
      vector_storage_bytes: null,
      vector_db: {
        mode: "server",
        connected: false,
        connection_latency_ms: null,
        last_error: "refused",
        message_he: "מסד הווקטורים אינו זמין",
        scene_vectors: null,
        object_vectors: null,
      },
    });
    expect(s.connected).toBe(false);
    expect(s.connectionLabel).toBe("לא מחובר");
    expect(s.storageLabel).toBe("לא זמין");
    expect(s.errorText).toBe("מסד הווקטורים אינו זמין");
    // Falls back to the legacy counters rather than showing blanks.
    expect(s.sceneVectors).toBe(54);
  });

  it("keeps counts null (unavailable) when the backend reports no counts", () => {
    const s = describeVectorDb({
      ...base,
      indexed_frame_count: null,
      indexed_object_count: null,
      indexed_video_count: null,
      vector_db: {
        mode: "server",
        connected: false,
        connection_latency_ms: null,
        last_error: "refused",
        scene_vectors: null,
        object_vectors: null,
      },
    });
    expect(s.sceneVectors).toBeNull();
    expect(s.objectVectors).toBeNull();
  });

  it("handles a missing status", () => {
    const s = describeVectorDb(null);
    expect(s.modeLabel).toBe("—");
    expect(s.storageLabel).toBe("לא זמין");
  });
});
