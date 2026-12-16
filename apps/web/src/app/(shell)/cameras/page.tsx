"use client";

import { useEffect } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { CamerasManagement } from "@/components/cameras/CamerasManagement";
import { legacyCameraToOps } from "@/components/operations/OperationsWorkspace";
import { LoadingBlock } from "@/components/ui/StateBlock";

/**
 * Cameras workspace — management list.
 * Deep link `?camera=` normalizes onto single-camera ops at `/?camera=`.
 */
function CamerasPageInner() {
  const router = useRouter();
  const search = useSearchParams();
  const camera = search.get("camera");
  const tab = search.get("tab");

  useEffect(() => {
    if (camera) {
      router.replace(legacyCameraToOps(camera, tab));
    }
  }, [camera, tab, router]);

  if (camera) return <LoadingBlock />;
  return <CamerasManagement />;
}

export default function CamerasPage() {
  return (
    <Suspense fallback={<LoadingBlock />}>
      <CamerasPageInner />
    </Suspense>
  );
}
