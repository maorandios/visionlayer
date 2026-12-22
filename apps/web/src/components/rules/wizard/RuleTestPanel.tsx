"use client";

import { useCallback, useEffect, useRef, useState } from "react";
import { Button } from "@/components/ui/Button";
import { useWizard } from "@/components/rules/wizard/wizard-context";
import { api } from "@/lib/api";
import { findFullFrameZone, FULL_FRAME_POINTS, FULL_FRAME_ZONE_NAME, wizardToRule } from "@/lib/rule-wizard/convert";
import { formatClockTime } from "@/lib/time";
import { useAuth } from "@/providers/AuthProvider";

type MatchRow = {
  status: string;
  timestamp?: string | null;
  object_class?: string | null;
  track_id?: number | null;
  spatial_event?: string | null;
  message_he?: string | null;
};

/**
 * Live draft rule test — uses server-side isolated evaluation on the same camera detections.
 * Does not create operational events.
 */
export function RuleTestPanel({
  onVerifiedChange,
}: {
  onVerifiedChange: (verified: boolean) => void;
}) {
  const { token } = useAuth();
  const { state, update, zones } = useWizard();
  const [running, setRunning] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [matches, setMatches] = useState<MatchRow[]>([]);
  const [cameraLive, setCameraLive] = useState<boolean | null>(null);
  const [expiresAt, setExpiresAt] = useState<string | null>(null);
  const pollRef = useRef<ReturnType<typeof setInterval> | null>(null);
  // Refs so unmount cleanup can stop an active session (state alone is stale in [] effect).
  const runningRef = useRef(false);
  const sessionIdRef = useRef<string | null>(null);
  const cameraIdRef = useRef(state.cameraId);
  const tokenRef = useRef(token);
  cameraIdRef.current = state.cameraId;
  tokenRef.current = token;

  const stopPoll = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  const stopTest = useCallback(async () => {
    if (!token || !state.cameraId) return;
    stopPoll();
    const sid = sessionIdRef.current;
    try {
      const status = await api.ruleTest.stop(token, state.cameraId, sid);
      const list = (status.matches ?? []) as MatchRow[];
      setMatches(list);
      const verified = list.length > 0;
      onVerifiedChange(verified);
      update({ testVerified: verified });
    } catch (e) {
      setError(e instanceof Error ? e.message : "עצירת הבדיקה נכשלה.");
    } finally {
      runningRef.current = false;
      sessionIdRef.current = null;
      setRunning(false);
    }
  }, [token, state.cameraId, stopPoll, onVerifiedChange, update]);

  useEffect(() => {
    return () => {
      stopPoll();
      const t = tokenRef.current;
      const cam = cameraIdRef.current;
      const sid = sessionIdRef.current;
      if (t && cam && runningRef.current) {
        // Pass session_id so a stale unmount never stops a newer tab's session.
        void api.ruleTest.stop(t, cam, sid).catch(() => undefined);
      }
    };
  }, [stopPoll]);

  async function ensureZoneForDraft(): Promise<typeof state> {
    let working = state;
    if (
      state.cameraId &&
      token &&
      ((state.useFullFrame && !state.zoneId) ||
        (state.scenarioId && !state.zoneId && !state.lineId && state.useFullFrame))
    ) {
      let ff = findFullFrameZone(zones, state.cameraId);
      if (!ff) {
        ff = await api.zones.create(token, state.cameraId, {
          name: FULL_FRAME_ZONE_NAME,
          kind: "polygon",
          points: FULL_FRAME_POINTS,
          enabled: true,
        });
        update({
          sessionCreatedZoneIds: [...state.sessionCreatedZoneIds, ff.id],
        });
      }
      working = { ...state, zoneId: ff.id, useFullFrame: true };
      update({ zoneId: ff.id });
    }
    return working;
  }

  async function startTest() {
    if (!token || !state.cameraId) return;
    setError(null);
    setMatches([]);
    onVerifiedChange(false);
    update({ testVerified: false });
    try {
      const working = await ensureZoneForDraft();
      const payload = wizardToRule(working, { name: working.name.trim() || "בדיקת טיוטה" });
      const start = await api.ruleTest.start(token, state.cameraId, {
        conditions: payload.conditions,
        cooldown_seconds: payload.cooldown_seconds,
        max_duration_seconds: 120,
      });
      setCameraLive(start.camera_live ?? null);
      setExpiresAt(start.expires_at ?? null);
      sessionIdRef.current = start.session_id ?? null;
      runningRef.current = true;
      setRunning(true);
      stopPoll();
      pollRef.current = setInterval(() => {
        void (async () => {
          try {
            const status = await api.ruleTest.status(token, state.cameraId!);
            setMatches((status.matches ?? []) as MatchRow[]);
            if (!status.active) {
              stopPoll();
              runningRef.current = false;
              setRunning(false);
              const list = (status.matches ?? []) as MatchRow[];
              const verified = list.length > 0;
              onVerifiedChange(verified);
              update({ testVerified: verified });
            }
          } catch {
            /* ignore transient poll errors */
          }
        })();
      }, 1500);
    } catch (e) {
      setError(e instanceof Error ? e.message : "הפעלת הבדיקה נכשלה.");
      runningRef.current = false;
      setRunning(false);
    }
  }

  return (
    <section className="space-y-3 rounded-lg border border-border bg-surface p-4" data-testid="wizard-rule-test">
      <div className="space-y-1">
        <h3 className="text-sm font-semibold text-ink">בדיקת חוק בזמן אמת</h3>
        <p className="text-xs text-ink-muted">
          מריץ את הטיוטה על זיהויים חיים של המצלמה — ללא יצירת אירועים תפעוליים וללא שינוי מדדים.
          בדיקה קצרה אינה מבטיחה דיוק עתידי.
        </p>
      </div>

      <div className="flex flex-wrap gap-2">
        {!running ? (
          <Button size="sm" onClick={() => void startTest()} data-testid="wizard-test-start">
            התחל בדיקה
          </Button>
        ) : (
          <Button size="sm" variant="secondary" onClick={() => void stopTest()} data-testid="wizard-test-stop">
            עצור בדיקה
          </Button>
        )}
        {running ? <span className="text-xs text-accent">בדיקה פעילה…</span> : null}
        {cameraLive === false ? (
          <span className="text-xs text-ink-muted">המצלמה אינה משדרת כרגע — לא יתקבלו תצפיות.</span>
        ) : null}
      </div>

      {expiresAt ? (
        <p className="text-xs text-ink-muted">
          מסתיימת אוטומטית ב־{formatClockTime(expiresAt)}
        </p>
      ) : null}

      {error ? (
        <p className="text-sm text-ink" role="alert">
          {error}
        </p>
      ) : null}

      {matches.length > 0 ? (
        <ul className="max-h-40 space-y-2 overflow-y-auto text-sm" data-testid="wizard-test-matches">
          {matches.map((m, i) => (
            <li key={`${m.timestamp}-${m.track_id}-${i}`} className="rounded-md border border-border px-2 py-1.5">
              <span className="font-medium text-ink">{m.message_he || m.spatial_event || "התאמה"}</span>
              <span className="mt-0.5 block text-xs text-ink-muted">
                {[m.object_class, m.track_id != null ? `מסלול ${m.track_id}` : null, m.timestamp ? formatClockTime(m.timestamp, { seconds: true }) : null]
                  .filter(Boolean)
                  .join(" · ")}
              </span>
            </li>
          ))}
        </ul>
      ) : running ? (
        <p className="text-xs text-ink-muted">ממתין להתאמה…</p>
      ) : matches.length === 0 && !running && cameraLive !== null ? (
        <p className="text-sm text-ink-muted" data-testid="wizard-test-no-match">
          לא נצפה אירוע תואם במהלך הבדיקה.
        </p>
      ) : null}
    </section>
  );
}
