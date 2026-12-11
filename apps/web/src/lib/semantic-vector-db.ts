import type { SemanticStatus } from "@/lib/types-semantic";

export type VectorDbSummary = {
  /** "Qdrant Server" | "Qdrant Local" | raw mode string */
  modeLabel: string;
  /** "מחובר (12 ms)" | "לא מחובר" */
  connectionLabel: string;
  connected: boolean;
  sceneVectors: number | null;
  objectVectors: number | null;
  /** MB string with a measurement label, or "לא זמין" - never a fabricated value. */
  storageLabel: string;
  errorText: string | null;
};

const MB = 1024 * 1024;

export function describeVectorDb(status: SemanticStatus | null): VectorDbSummary {
  const vdb = status?.vector_db;
  const mode = vdb?.mode ?? null;
  const modeLabel =
    mode === "server" ? "Qdrant Server" : mode === "local" ? "Qdrant Local" : mode ? String(mode) : "—";
  const connected = Boolean(vdb?.connected);
  const latency = vdb?.connection_latency_ms;
  const connectionLabel = !vdb
    ? "—"
    : connected
      ? `מחובר${typeof latency === "number" ? ` (${latency.toFixed(1)} ms)` : ""}`
      : "לא מחובר";

  const bytes = status?.vector_storage_bytes;
  let storageLabel = "לא זמין";
  if (typeof bytes === "number") {
    const mb = (bytes / MB).toFixed(1);
    storageLabel =
      mode === "server" ? `${mb} MB (נתוני וקטורים לוגיים, לפי Qdrant Server)` : `${mb} MB (דיסק)`;
  }

  return {
    modeLabel,
    connectionLabel,
    connected,
    // null = unavailable (e.g. Server down) - never rendered as a fabricated 0.
    sceneVectors: vdb?.scene_vectors ?? status?.indexed_frame_count ?? null,
    objectVectors: vdb?.object_vectors ?? status?.indexed_object_count ?? null,
    storageLabel,
    errorText: connected ? null : (vdb?.message_he ?? vdb?.last_error ?? status?.vector_store_error ?? null),
  };
}
