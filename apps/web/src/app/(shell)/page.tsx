"use client";

import { Suspense } from "react";
import { useSearchParams } from "next/navigation";
import { ControlMonitoringWorkspace } from "@/components/control/ControlMonitoringWorkspace";
import { OperationsWorkspace } from "@/components/operations/OperationsWorkspace";
import { LoadingBlock } from "@/components/ui/StateBlock";

/**
 * `/` — Control & Monitoring (video wall).
 * `/?camera=` — single-camera operations workspace (preserved deep link).
 */
function HomeInner() {
  const search = useSearchParams();
  if (search.get("camera")) {
    return <OperationsWorkspace />;
  }
  return <ControlMonitoringWorkspace />;
}

export default function HomePage() {
  return (
    <Suspense fallback={<LoadingBlock />}>
      <HomeInner />
    </Suspense>
  );
}
