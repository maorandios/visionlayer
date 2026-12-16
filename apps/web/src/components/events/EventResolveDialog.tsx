"use client";

import { useEffect, useState } from "react";
import { Button } from "@/components/ui/Button";
import { DISPOSITIONS } from "@/lib/event-workspace";
import type { EventResolutionDisposition } from "@/lib/types";
import { t } from "@/i18n/he";

type Props = {
  open: boolean;
  busy?: boolean;
  onCancel: () => void;
  onConfirm: (disposition: EventResolutionDisposition, reason: string) => void;
};

export function EventResolveDialog({ open, busy = false, onCancel, onConfirm }: Props) {
  const [disposition, setDisposition] = useState<EventResolutionDisposition | "">("");
  const [reason, setReason] = useState("");

  useEffect(() => {
    if (!open) return;
    setDisposition("");
    setReason("");
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape" && !busy) onCancel();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, busy, onCancel]);

  if (!open) return null;

  return (
    <div
      className="fixed inset-0 z-50 flex items-end justify-center bg-canvas/70 p-3 backdrop-blur-sm md:items-center"
      role="presentation"
      onClick={() => !busy && onCancel()}
      data-testid="event-resolve-dialog"
    >
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="resolve-title"
        className="glass-strong w-full max-w-md rounded-xl p-5"
        onClick={(e) => e.stopPropagation()}
      >
        <h2 id="resolve-title" className="text-base font-semibold text-ink">
          {t("resolveEvent")}
        </h2>
        <p className="mt-2 text-sm text-ink-muted">{t("noThreatUntilClassified")}</p>

        <fieldset className="mt-4 space-y-2">
          <legend className="mb-1 text-xs font-medium text-ink-muted">{t("resolveDisposition")}</legend>
          {DISPOSITIONS.map((d) => (
            <label
              key={d.value}
              className="flex cursor-pointer items-start gap-2 rounded-md border border-border px-3 py-2 text-sm hover:bg-white/[0.03]"
            >
              <input
                type="radio"
                name="disposition"
                value={d.value}
                checked={disposition === d.value}
                onChange={() => setDisposition(d.value)}
                className="mt-1"
                data-testid={`disposition-${d.value}`}
              />
              <span>{d.labelHe}</span>
            </label>
          ))}
        </fieldset>

        <label className="mt-4 block space-y-1 text-xs text-ink-muted">
          <span>{t("resolveNote")}</span>
          <textarea
            className="min-h-[4.5rem] w-full rounded-md border border-border bg-surface px-3 py-2 text-sm text-ink"
            value={reason}
            onChange={(e) => setReason(e.target.value)}
            data-testid="resolve-reason"
          />
        </label>

        <div className="mt-5 grid grid-cols-2 gap-2">
          <Button variant="secondary" onClick={onCancel} disabled={busy}>
            {t("cancel")}
          </Button>
          <Button
            onClick={() => {
              if (!disposition) return;
              onConfirm(disposition, reason.trim());
            }}
            disabled={busy || !disposition}
            data-testid="resolve-confirm"
          >
            {busy ? t("actionPending") : t("resolveConfirm")}
          </Button>
        </div>
      </div>
    </div>
  );
}
