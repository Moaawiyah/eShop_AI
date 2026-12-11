"use client";

import dynamic from "next/dynamic";

import { Skeleton } from "@/components/ui/skeleton";

/** Loads the charting library only on the dashboard, in the browser (ADR-0015). */
export const RevenueChartLoader = dynamic(() => import("./revenue-chart"), {
  ssr: false,
  loading: () => <Skeleton className="h-full w-full" />,
});
