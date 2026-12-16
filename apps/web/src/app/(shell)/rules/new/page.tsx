"use client";

import { Suspense, useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { LoadingBlock } from "@/components/ui/StateBlock";

/**
 * Phase 3.3.5C: production rule creation is camera-centric only.
 * - ?cameraId=… → redirect to camera Rules tab (wizard opens from ops panel).
 * - Lab deep-links with cameraId still land on the camera (or lab return).
 * - Without camera context → home / camera navigation.
 */
function NewRuleRedirectInner() {
  const router = useRouter();
  const search = useSearchParams();
  const cameraId = search.get("cameraId");
  const fromLab = search.get("lab") === "1";

  useEffect(() => {
    if (cameraId) {
      if (fromLab) {
        const params = new URLSearchParams();
        const asset = search.get("assetId");
        const run = search.get("runId");
        if (asset) params.set("asset", asset);
        if (run) params.set("run", run);
        const q = params.toString();
        // Lab should open camera-scoped create; prefer returning to lab with camera hint.
        router.replace(`/?camera=${encodeURIComponent(cameraId)}&tab=rules&createRule=1`);
        return;
      }
      router.replace(`/?camera=${encodeURIComponent(cameraId)}&tab=rules&createRule=1`);
      return;
    }
    router.replace("/");
  }, [cameraId, fromLab, router, search]);

  return <LoadingBlock />;
}

export default function NewRulePage() {
  return (
    <Suspense fallback={<LoadingBlock />}>
      <NewRuleRedirectInner />
    </Suspense>
  );
}
