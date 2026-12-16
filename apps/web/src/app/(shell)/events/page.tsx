"use client";

import { useSearchParams } from "next/navigation";
import { Suspense } from "react";
import { EventWorkspace } from "@/components/events/EventWorkspace";
import { LoadingBlock } from "@/components/ui/StateBlock";

function EventsInner() {
  const searchParams = useSearchParams();
  const returnTo = searchParams.get("returnTo");
  const labReturn = returnTo && returnTo.startsWith("/dev/video-lab") ? returnTo : null;

  return <EventWorkspace mode="global" labReturnTo={labReturn} />;
}

export default function EventsPage() {
  return (
    <Suspense fallback={<LoadingBlock />}>
      <EventsInner />
    </Suspense>
  );
}
