"use client";

import { Trash2 } from "lucide-react";
import { useMemo, useState } from "react";
import { Button } from "@/components/ui/Button";
import { ConfirmDialog } from "@/components/ui/ConfirmDialog";
import { t } from "@/i18n/he";
import type { Line, Rule, Zone } from "@/lib/types";

type Props = {
  zones: Zone[];
  lines: Line[];
  rules: Rule[];
  onDeleteZone: (zoneId: string) => Promise<void>;
  onDeleteLine: (lineId: string) => Promise<void>;
  onDeleteAll: () => Promise<void>;
  selectedZoneId?: string | null;
  selectedLineId?: string | null;
  onSelectZone?: (zoneId: string | null) => void;
  onSelectLine?: (lineId: string | null) => void;
};

function linkedRuleCount(
  rules: Rule[],
  opts: { zoneId?: string; lineId?: string },
): number {
  return rules.filter((r) => {
    const c = r.conditions ?? {};
    if (opts.zoneId && c.zone_id === opts.zoneId) return true;
    if (opts.lineId && c.line_id === opts.lineId) return true;
    return false;
  }).length;
}

/**
 * Camera-scoped zones + lines so orphan geometries (visible in spatial diag)
 * are manageable from the Rules tab — not only from Video Lab.
 */
export function CameraGeometriesSection({
  zones,
  lines,
  rules,
  onDeleteZone,
  onDeleteLine,
  onDeleteAll,
  selectedZoneId = null,
  selectedLineId = null,
  onSelectZone,
  onSelectLine,
}: Props) {
  const [busyId, setBusyId] = useState<string | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const [pending, setPending] = useState<
    | { kind: "zone"; id: string; name: string; linked: number }
    | { kind: "line"; id: string; name: string; linked: number }
    | null
  >(null);

  const total = zones.length + lines.length;
  const orphanCount = useMemo(() => {
    let n = 0;
    for (const z of zones) {
      if (linkedRuleCount(rules, { zoneId: z.id }) === 0) n += 1;
    }
    for (const ln of lines) {
      if (linkedRuleCount(rules, { lineId: ln.id }) === 0) n += 1;
    }
    return n;
  }, [zones, lines, rules]);

  if (total === 0) return null;

  async function runDelete() {
    if (!pending) return;
    setBusyId(pending.id);
    try {
      if (pending.kind === "zone") await onDeleteZone(pending.id);
      else await onDeleteLine(pending.id);
      setPending(null);
    } finally {
      setBusyId(null);
    }
  }

  async function runDeleteAll() {
    setBusyId("__all__");
    try {
      await onDeleteAll();
      setConfirmAll(false);
    } finally {
      setBusyId(null);
    }
  }

  return (
    <div className="space-y-3" data-testid="camera-geometries-section">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div>
          <h3 className="text-sm font-semibold text-ink">{t("cameraZonesLines")}</h3>
          <p className="text-xs text-ink-muted">
            {total === 1
              ? t("geometriesCountOne")
              : t("geometriesCountMany").replace("{n}", String(total))}
            {orphanCount > 0 ? ` · ${orphanCount} ${t("geometriesOrphanSuffix")}` : null}
          </p>
        </div>
        <Button
          size="sm"
          variant="secondary"
          onClick={() => setConfirmAll(true)}
          disabled={busyId !== null}
          data-testid="geometries-delete-all"
        >
          <Trash2 className="h-3.5 w-3.5" strokeWidth={2} aria-hidden />
          {t("geometriesDeleteAll")}
        </Button>
      </div>

      {zones.length > 0 ? (
        <div className="space-y-1.5" data-testid="geometries-zones">
          <p className="text-[11px] font-medium uppercase tracking-wide text-ink-faint">
            {t("zonesSection")}
          </p>
          <ul className="list-none space-y-1">
            {zones.map((z) => {
              const linked = linkedRuleCount(rules, { zoneId: z.id });
              const selected = selectedZoneId === z.id;
              return (
                <li key={z.id}>
                  <div
                    className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 ${
                      selected ? "border-accent bg-accent/5" : "border-border bg-surface/40"
                    }`}
                  >
                    <button
                      type="button"
                      className="min-w-0 flex-1 text-start"
                      onClick={() => {
                        onSelectZone?.(selected ? null : z.id);
                        onSelectLine?.(null);
                      }}
                      data-testid={`geometry-zone-${z.id}`}
                    >
                      <span className="block truncate text-sm text-ink">{z.name}</span>
                      <span className="block text-[11px] text-ink-muted">
                        {linked > 0
                          ? t("geometryLinkedRules").replace("{n}", String(linked))
                          : t("geometryNoRule")}
                      </span>
                    </button>
                    <button
                      type="button"
                      className="shrink-0 rounded-md p-1.5 text-ink-muted hover:bg-danger/10 hover:text-danger"
                      title={t("delete")}
                      disabled={busyId !== null}
                      onClick={() =>
                        setPending({ kind: "zone", id: z.id, name: z.name, linked })
                      }
                      data-testid={`geometry-delete-zone-${z.id}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" strokeWidth={2} aria-hidden />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      {lines.length > 0 ? (
        <div className="space-y-1.5" data-testid="geometries-lines">
          <p className="text-[11px] font-medium uppercase tracking-wide text-ink-faint">
            {t("linesSection")}
          </p>
          <ul className="list-none space-y-1">
            {lines.map((ln) => {
              const linked = linkedRuleCount(rules, { lineId: ln.id });
              const selected = selectedLineId === ln.id;
              return (
                <li key={ln.id}>
                  <div
                    className={`flex items-center gap-2 rounded-lg border px-2.5 py-2 ${
                      selected ? "border-accent bg-accent/5" : "border-border bg-surface/40"
                    }`}
                  >
                    <button
                      type="button"
                      className="min-w-0 flex-1 text-start"
                      onClick={() => {
                        onSelectLine?.(selected ? null : ln.id);
                        onSelectZone?.(null);
                      }}
                      data-testid={`geometry-line-${ln.id}`}
                    >
                      <span className="block truncate text-sm text-ink">{ln.name}</span>
                      <span className="block text-[11px] text-ink-muted">
                        {linked > 0
                          ? t("geometryLinkedRules").replace("{n}", String(linked))
                          : t("geometryNoRule")}
                      </span>
                    </button>
                    <button
                      type="button"
                      className="shrink-0 rounded-md p-1.5 text-ink-muted hover:bg-danger/10 hover:text-danger"
                      title={t("delete")}
                      disabled={busyId !== null}
                      onClick={() =>
                        setPending({ kind: "line", id: ln.id, name: ln.name, linked })
                      }
                      data-testid={`geometry-delete-line-${ln.id}`}
                    >
                      <Trash2 className="h-3.5 w-3.5" strokeWidth={2} aria-hidden />
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        </div>
      ) : null}

      <ConfirmDialog
        open={pending !== null}
        title={pending?.kind === "zone" ? t("deleteZone") : t("deleteLine")}
        description={
          pending
            ? pending.linked > 0
              ? `${pending.name} — ${t("geometryDeleteLinkedHint").replace("{n}", String(pending.linked))}`
              : `${pending.name} — ${t("geometryDeleteConfirm")}`
            : undefined
        }
        confirmLabel={t("delete")}
        onConfirm={() => void runDelete()}
        onCancel={() => setPending(null)}
        busy={busyId !== null}
      />
      <ConfirmDialog
        open={confirmAll}
        title={t("geometriesDeleteAll")}
        description={t("geometriesDeleteAllConfirm").replace("{n}", String(total))}
        confirmLabel={t("delete")}
        onConfirm={() => void runDeleteAll()}
        onCancel={() => setConfirmAll(false)}
        busy={busyId !== null}
      />
    </div>
  );
}
