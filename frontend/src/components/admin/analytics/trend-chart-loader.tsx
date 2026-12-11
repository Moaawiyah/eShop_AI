"use client";

import dynamic from "next/dynamic";

import { Skeleton } from "@/components/ui/skeleton";

/** Loads the charting library only on admin pages, in the browser (ADR-0015). */
export const TrendChartLoader = dynamic(() => import("./trend-chart"), {
  ssr: false,
  loading: () => <Skeleton className="h-full w-full" />,
});
