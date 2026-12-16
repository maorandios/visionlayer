"use client";

import Link from "next/link";
import { Suspense } from "react";
import SemanticLabPage from "@/app/(shell)/dev/semantic-lab/page";
import { LoadingBlock } from "@/components/ui/StateBlock";
import { isDevEnvironment } from "@/lib/navigation";
import { useAuth } from "@/providers/AuthProvider";
import { t } from "@/i18n/he";

/**
 * Investigation workspace — integrates existing semantic search.
 * Coverage is indexed video assets only (not live camera indexing).
 */
function InvestigationInner() {
  const { hub } = useAuth();
  const semanticOn = Boolean(hub?.features?.semantic_search);
  const isDev = isDevEnvironment(hub);

  return (
    <div className="flex h-full min-h-0 flex-col overflow-hidden" data-testid="investigation-workspace" dir="rtl">
      <div className="cc-toolbar flex shrink-0 flex-wrap items-center justify-between gap-2 px-3 py-1.5">
        <div>
          <h1 className="text-sm font-semibold text-ink">{t("navInvestigation")}</h1>
          <p className="text-[11px] text-ink-muted">{t("investigationHint")}</p>
        </div>
        {isDev ? (
          <Link href="/dev/semantic-lab" className="text-[10px] text-ink-faint hover:text-ink-muted">
            {t("investigationDevLab")}
          </Link>
        ) : null}
      </div>
      <div className="min-h-0 flex-1 overflow-y-auto p-3">
        {!semanticOn ? (
          <p className="text-sm text-ink-muted" data-testid="investigation-unavailable">
            {t("investigationUnavailable")}
          </p>
        ) : (
          <SemanticLabPage />
        )}
      </div>
    </div>
  );
}

export default function InvestigationPage() {
  return (
    <Suspense fallback={<LoadingBlock />}>
      <InvestigationInner />
    </Suspense>
  );
}
