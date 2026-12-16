"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { Plus } from "lucide-react";
import { useCallback, useEffect, useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { EmptyBlock, ErrorBlock, LoadingBlock } from "@/components/ui/StateBlock";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import {
  cameraUiStatusDotClass,
  cameraUiStatusLabelHe,
  resolveCameraUiStatus,
} from "@/lib/camera-status";
import type { Camera, Rule } from "@/lib/types";
import { useAuth } from "@/providers/AuthProvider";
import { isVirtualCamera, useCatalog } from "@/providers/CatalogProvider";
import { useEvents } from "@/providers/EventsProvider";

/**
 * Camera management workspace — compact operational list (not promotional cards).
 * Single-camera ops opens via /?camera= (preserved camera-centric workflow).
 */
export function CamerasManagement() {
  const router = useRouter();
  const { token } = useAuth();
  const { rulesForCamera } = useCatalog();
  const { events } = useEvents();
  const [cameras, setCameras] = useState<Camera[]>([]);
  const [rules, setRules] = useState<Rule[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    if (!token) return;
    setLoading(true);
    setError(null);
    try {
      const [cams, allRules] = await Promise.all([api.cameras.list(token), api.rules.list(token)]);
      setCameras(cams);
      setRules(allRules);
    } catch {
      setError(t("dataLoadError"));
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void load();
  }, [load]);

  const ruleCount = useCallback(
    (cameraId: string) => {
      const fromCatalog = rulesForCamera(cameraId);
      const list = fromCatalog.length > 0 ? fromCatalog : rules.filter((r) => r.conditions.camera_id === cameraId);
      return list.filter((r) => r.enabled).length;
    },
    [rules, rulesForCamera],
  );

  const newEventsFor = useCallback(
    (id: string) => events.filter((e) => e.camera_id === id && e.state === "new" && !e.source_analysis_run_id).length,
    [events],
  );

  const rows = useMemo(() => {
    const real = cameras.filter((c) => !isVirtualCamera(c));
    const virtual = cameras.filter((c) => isVirtualCamera(c));
    return { real, virtual };
  }, [cameras]);

  if (loading && cameras.length === 0) return <LoadingBlock />;
  if (error) return <ErrorBlock message={error} onRetry={load} />;

  if (cameras.length === 0) {
    return (
      <div className="flex h-full items-center justify-center p-6" data-testid="cameras-mgmt-empty">
        <EmptyBlock
          message={t("opsEmptyTitle")}
          hint={t("opsEmptyBody")}
          action={
            <Link href="/cameras/new">
              <Button>
                <Plus className="h-4 w-4" aria-hidden />
                {t("cameraAddCta")}
              </Button>
            </Link>
          }
        />
      </div>
    );
  }

  const renderTable = (list: Camera[], testId: string) => (
    <div className="overflow-x-auto border border-border" data-testid={testId}>
      <table className="w-full min-w-[36rem] border-collapse text-start text-sm">
        <thead className="bg-muted text-[11px] text-ink-muted">
          <tr>
            <th className="border-b border-border px-3 py-2 font-medium">{t("cameraName")}</th>
            <th className="border-b border-border px-3 py-2 font-medium">{t("cameraLocation")}</th>
            <th className="border-b border-border px-3 py-2 font-medium">{t("cameraStatusCol")}</th>
            <th className="border-b border-border px-3 py-2 font-medium">{t("rulesShort")}</th>
            <th className="border-b border-border px-3 py-2 font-medium">{t("eventsShort")}</th>
            <th className="border-b border-border px-3 py-2 font-medium">{t("actions")}</th>
          </tr>
        </thead>
        <tbody>
          {list.map((cam) => {
            const ui = resolveCameraUiStatus({ enabled: cam.enabled, status: cam.status });
            const nRules = ruleCount(cam.id);
            const nEvents = newEventsFor(cam.id);
            return (
              <tr
                key={cam.id}
                className="border-b border-border/80 hover:bg-white/[0.03]"
                data-testid="camera-mgmt-row"
                data-camera-id={cam.id}
              >
                <td className="px-3 py-2 font-medium text-ink">{cam.name}</td>
                <td className="px-3 py-2 text-ink-muted">{cam.location || "—"}</td>
                <td className="px-3 py-2">
                  <span className="inline-flex items-center gap-1.5 text-ink-muted">
                    <span className={`h-1.5 w-1.5 rounded-full ${cameraUiStatusDotClass(ui)}`} aria-hidden />
                    {cameraUiStatusLabelHe(ui)}
                  </span>
                </td>
                <td className="px-3 py-2 tabular-nums text-ink">{nRules}</td>
                <td className="px-3 py-2 tabular-nums">
                  {nEvents > 0 ? <span className="text-danger">{nEvents}</span> : <span className="text-ink-faint">0</span>}
                </td>
                <td className="px-3 py-2">
                  <div className="flex flex-wrap gap-1.5">
                    <button
                      type="button"
                      className="rounded-sm border border-border px-2 py-1 text-[11px] text-ink-muted hover:bg-white/5 hover:text-ink"
                      onClick={() => router.push(`/?camera=${encodeURIComponent(cam.id)}`)}
                    >
                      {t("cameraOpenLive")}
                    </button>
                    <button
                      type="button"
                      className="rounded-sm border border-border px-2 py-1 text-[11px] text-ink-muted hover:bg-white/5 hover:text-ink"
                      onClick={() =>
                        router.push(`/?camera=${encodeURIComponent(cam.id)}&tab=rules`)
                      }
                    >
                      {t("cameraOpenRules")}
                    </button>
                    <Link
                      href={`/cameras/${cam.id}/edit`}
                      className="rounded-sm border border-border px-2 py-1 text-[11px] text-ink-muted hover:bg-white/5 hover:text-ink"
                    >
                      {t("cameraEdit")}
                    </Link>
                  </div>
                </td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );

  return (
    <div className="flex h-full min-h-0 flex-col gap-3 overflow-y-auto p-3" data-testid="cameras-management" dir="rtl">
      <div className="flex flex-wrap items-end justify-between gap-2">
        <div>
          <h1 className="text-base font-semibold text-ink">{t("camerasMgmtTitle")}</h1>
          <p className="text-xs text-ink-muted">{t("camerasMgmtSubtitle")}</p>
        </div>
        <Link href="/cameras/new">
          <Button size="sm" data-testid="cameras-mgmt-add">
            <Plus className="h-4 w-4" aria-hidden />
            {t("cameraAddCta")}
          </Button>
        </Link>
      </div>

      {rows.real.length > 0 ? renderTable(rows.real, "cameras-mgmt-production") : null}
      {rows.virtual.length > 0 ? (
        <section className="space-y-2">
          <p className="text-[11px] font-medium uppercase tracking-wide text-ink-muted">
            {t("developmentSources")}
          </p>
          {renderTable(rows.virtual, "cameras-mgmt-dev")}
        </section>
      ) : null}
      {rows.real.length === 0 && rows.virtual.length === 0 ? renderTable(cameras, "cameras-mgmt-all") : null}
    </div>
  );
}
