"use client";

import { useRouter } from "next/navigation";
import { useEffect, useMemo, useRef, useState } from "react";
import { opsHref } from "@/components/operations/ops-url";
import { t } from "@/i18n/he";
import { api } from "@/lib/api";
import { requestExperienceCamera } from "@/lib/experience-select";
import type { MetricDefinition } from "@/lib/metric-wizard/types";
import { useAuth } from "@/providers/AuthProvider";
import { isVirtualCamera, useCatalog } from "@/providers/CatalogProvider";

type Item = {
  id: string;
  kind: string;
  label: string;
  hint: string;
  run: () => void;
};

type Props = { onClose: () => void };

function includes(query: string, ...parts: Array<string | null | undefined>): boolean {
  const needle = query.trim().toLowerCase();
  if (!needle) return true;
  return parts.some((part) => (part ?? "").toLowerCase().includes(needle));
}

/** Ctrl+K search over cameras, rules, metrics, routes, and indexed semantic search. */
export function CommandPalette({ onClose }: Props) {
  const router = useRouter();
  const { token, hub } = useAuth();
  const { cameras, rules, cameraName } = useCatalog();
  const inputRef = useRef<HTMLInputElement>(null);
  const [query, setQuery] = useState("");
  const [active, setActive] = useState(0);
  const [metrics, setMetrics] = useState<MetricDefinition[]>([]);

  useEffect(() => {
    inputRef.current?.focus();
  }, []);

  useEffect(() => {
    if (!token) return;
    let cancelled = false;
    const ids = cameras.filter((camera) => !isVirtualCamera(camera)).map((camera) => camera.id);
    (async () => {
      const lists = await Promise.all(ids.map((id) => api.metricDefinitions.list(token, id).catch(() => [] as MetricDefinition[])));
      if (!cancelled) setMetrics(lists.flat());
    })();
    return () => {
      cancelled = true;
    };
  }, [token, cameras]);

  const items = useMemo(() => {
    const semanticOn = Boolean(hub?.features?.semantic_search);
    const real = cameras.filter((camera) => !isVirtualCamera(camera));
    const list = real.length > 0 ? real : cameras;
    const out: Item[] = [];
    const camerasMatched: Item[] = [];
    const rulesMatched: Item[] = [];
    const metricsMatched: Item[] = [];

    for (const camera of list) {
      if (!includes(query, camera.name, camera.location, camera.id)) continue;
      camerasMatched.push({
        id: `cam-${camera.id}`,
        kind: t("x2KindCamera"),
        label: camera.name,
        hint: camera.enabled ? t("x2OpenWorkspace") : t("liveStateDisabled"),
        run: () => requestExperienceCamera(camera.id),
      });
    }
    for (const rule of rules) {
      if (!includes(query, rule.name)) continue;
      rulesMatched.push({
        id: `rule-${rule.id}`,
        kind: t("x2KindRule"),
        label: rule.name,
        hint: rule.enabled ? t("liRulesActive") : t("liveStateDisabled"),
        run: () => router.push(`/rules/${rule.id}`),
      });
    }
    for (const metric of metrics) {
      if (!includes(query, metric.name, cameraName(metric.camera_id))) continue;
      metricsMatched.push({
        id: `metric-${metric.id}`,
        kind: t("x2KindMetric"),
        label: metric.name,
        hint: cameraName(metric.camera_id),
        run: () => router.push(opsHref(metric.camera_id, "activity")),
      });
    }
    const perKind = query.trim() ? 6 : 3;
    out.push(...camerasMatched.slice(0, perKind), ...rulesMatched.slice(0, perKind), ...metricsMatched.slice(0, perKind));

    const pages: Item[] = [
      { id: "page-events", kind: t("x2KindPage"), label: t("navEvents"), hint: t("liAllHistory"), run: () => router.push("/events") },
      { id: "page-cameras", kind: t("x2KindPage"), label: t("navCameras"), hint: t("camerasMgmtSubtitle"), run: () => router.push("/cameras") },
      { id: "page-activity", kind: t("x2KindPage"), label: t("navActivity"), hint: t("activityHint"), run: () => router.push("/activity") },
      {
        id: "page-investigation",
        kind: t("x2KindPage"),
        label: t("navInvestigation"),
        hint: semanticOn ? t("x2SemanticHint") : t("investigationUnavailable"),
        run: () => router.push("/investigation"),
      },
    ];
    for (const page of pages) {
      if (includes(query, page.label, page.hint)) out.push(page);
    }
    if (semanticOn && query.trim().length >= 2) {
      out.push({
        id: "semantic",
        kind: t("x2Semantic"),
        label: t("x2Semantic"),
        hint: t("x2SemanticHint"),
        run: () => router.push("/investigation"),
      });
    }
    return out.slice(0, 14);
  }, [cameras, rules, metrics, query, hub, cameraName, router]);

  useEffect(() => {
    setActive(0);
  }, [query]);

  const choose = (item: Item | undefined) => {
    if (!item) return;
    item.run();
    onClose();
  };

  return (
    <div className="fixed inset-0 z-[80] flex items-start justify-center bg-black/55 px-4 pt-[12vh]" role="presentation" onMouseDown={onClose}>
      <div
        role="dialog"
        aria-modal="true"
        aria-label={t("x2SearchLabel")}
        data-testid="command-palette"
        className="vl-rise w-full max-w-xl overflow-hidden rounded-lg border border-border bg-[#141718] shadow-[0_16px_48px_rgba(0,0,0,0.45)]"
        dir="rtl"
        onMouseDown={(event) => event.stopPropagation()}
      >
        <input
          ref={inputRef}
          data-testid="command-palette-input"
          value={query}
          onChange={(event) => setQuery(event.target.value)}
          placeholder={t("x2Search")}
          className="w-full border-b border-border bg-transparent px-3 py-3 text-[14px] text-ink outline-none placeholder:text-ink-faint"
          onKeyDown={(event) => {
            if (event.key === "Escape") {
              event.preventDefault();
              onClose();
            } else if (event.key === "ArrowDown") {
              event.preventDefault();
              setActive((index) => Math.min(items.length - 1, index + 1));
            } else if (event.key === "ArrowUp") {
              event.preventDefault();
              setActive((index) => Math.max(0, index - 1));
            } else if (event.key === "Enter") {
              event.preventDefault();
              choose(items[active]);
            }
          }}
        />
        <ul className="max-h-[50vh] overflow-y-auto py-1" role="listbox">
          {items.length === 0 ? (
            <li className="px-3 py-3 text-[13px] text-ink-muted">{t("x2NoResults")}</li>
          ) : (
            items.map((item, index) => (
              <li key={item.id} role="option" aria-selected={index === active}>
                <button
                  type="button"
                  className={`flex w-full items-baseline gap-2 px-3 py-2 text-start ${index === active ? "bg-accent/15 text-ink" : "text-ink-muted hover:bg-white/5"}`}
                  onMouseEnter={() => setActive(index)}
                  onClick={() => choose(item)}
                >
                  <span className="w-16 shrink-0 text-[11px] text-accent">{item.kind}</span>
                  <span className="min-w-0 flex-1 truncate text-[13px] text-ink">{item.label}</span>
                  <span className="max-w-[40%] truncate text-[12px] text-ink-faint">{item.hint}</span>
                </button>
              </li>
            ))
          )}
        </ul>
      </div>
    </div>
  );
}
