"use client";

import { Suspense } from "react";
import InsightsPage from "@/app/(shell)/insights/page";
import { LoadingBlock } from "@/components/ui/StateBlock";
import { t } from "@/i18n/he";

/**
 * Activity workspace — existing metrics system in operational shell.
 * Continuous metrics remain distinct from security alerts.
 */
export default function ActivityPage() {
  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden" data-testid="activity-workspace" dir="rtl">
      <div className="cc-toolbar flex shrink-0 flex-wrap items-center gap-2 px-3 py-1.5">
        <div>
          <h1 className="text-sm font-semibold text-ink">{t("navActivity")}</h1>
          <p className="text-[11px] text-ink-muted">{t("activityHint")}</p>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        <Suspense fallback={<LoadingBlock />}>
          <InsightsPage />
        </Suspense>
      </div>
    </div>
  );
}
