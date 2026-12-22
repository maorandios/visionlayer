import { t } from "@/i18n/he";
import type { EventEvidence, EventItem } from "@/lib/types";

const PREPARING = new Set(["pending", "recording", "processing"]);

export function evidenceReason(evidence: EventEvidence | null, event: EventItem): string | null {
  if (evidence?.reason_code) return evidence.reason_code;
  if (evidence?.failure_reason) return evidence.failure_reason;
  const payloadReason = event.payload?.clip_unavailable_reason;
  return typeof payloadReason === "string" ? payloadReason : null;
}

/** Operator message for evidence availability. Null means the clip can be offered. */
export function evidenceStatusMessage(evidence: EventEvidence | null, event: EventItem): string | null {
  const status = evidence?.status;
  const reason = evidenceReason(evidence, event);
  const playable = Boolean(event.has_clip || evidence?.clip_available);

  if (status && PREPARING.has(status)) return t("liEvidencePreparing");
  if (status === "partial") return t("liEvidencePartial");
  if (status === "failed") return t("liEvidenceFailed");
  if (status === "expired") return t("liEvidenceExpired");
  if (playable && (status === "ready" || !status)) return null;

  if (
    reason === "recording_not_authorized" ||
    reason === "live_source_no_recorder" ||
    event.camera_id.startsWith("cam_live_seattle")
  ) {
    return t("liEvidenceNotAuthorized");
  }
  if (reason === "recording_disabled") return t("liEvidenceRecordingDisabled");
  if (reason === "buffer_warming" || reason === "no_rolling_buffer" || reason === "buffer_stopped") {
    return t("liEvidenceBufferWarming");
  }
  if (reason === "historical_no_video" || reason === "no_evidence_record" || evidence?.legacy) {
    return t("liEvidenceHistoricalNoVideo");
  }
  if (!playable) return t("liEvidenceHistoricalNoVideo");
  return null;
}

export function evidencePlayable(evidence: EventEvidence | null, event: EventItem): boolean {
  const status = evidence?.status;
  if (status === "expired" || status === "failed" || status === "unavailable") return false;
  if (status && PREPARING.has(status)) return false;
  return Boolean(event.has_clip || evidence?.clip_available);
}
