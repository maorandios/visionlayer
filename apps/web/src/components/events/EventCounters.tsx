"use client";

import type { EventCounts } from "@/lib/types";
import { t } from "@/i18n/he";

type Props = {
  counts: EventCounts | null;
  filtered: boolean;
  activeState?: string | null;
  onSelectState?: (state: string | null) => void;
};

function countFor(counts: EventCounts | null, state: string): number {
  if (!counts) return 0;
  return counts.by_state[state] ?? 0;
}

export function EventCounters({ counts, filtered, activeState, onSelectState }: Props) {
  const items = [
    { state: "new", label: t("stateNew"), testId: "counter-new" },
    { state: "in_progress", label: t("stateInProgress"), testId: "counter-in-progress" },
    { state: "resolved", label: t("stateResolved"), testId: "counter-resolved" },
  ] as const;

  return (
    <div className="space-y-1.5" data-testid="event-counters">
      <div className="grid grid-cols-3 gap-2">
        {items.map((item) => {
          const active = activeState === item.state;
          return (
            <button
              key={item.state}
              type="button"
              data-testid={item.testId}
              onClick={() => onSelectState?.(active ? null : item.state)}
              className={`rounded-lg border px-2 py-2 text-center transition ${
                active
                  ? "border-accent/50 bg-accent-soft/30"
                  : "border-border bg-surface/40 hover:bg-white/[0.03]"
              }`}
            >
              <div className="text-lg font-semibold tabular-nums text-ink">
                {countFor(counts, item.state)}
              </div>
              <div className="text-[11px] text-ink-muted">{item.label}</div>
            </button>
          );
        })}
      </div>
      <p className="text-[11px] text-ink-faint" data-testid="event-counters-scope">
        {filtered ? t("countersScopeFiltered") : t("countersScopeAll")}
        {counts ? ` · סה״כ ${counts.total}` : null}
      </p>
    </div>
  );
}
