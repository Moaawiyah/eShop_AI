"use client";

import {
  Bar,
  BarChart,
  CartesianGrid,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";

import type { AnalyticsTrendPoint } from "@/lib/api/models";
import { formatUsd } from "@/lib/format/money";

import { shortDay } from "./format";

/** Revenue per bucket (UTC day or week). Colours are design tokens, so both themes follow. */
export default function TrendChart({
  points,
}: {
  points: AnalyticsTrendPoint[];
}) {
  return (
    <ResponsiveContainer
      width="100%"
      height="100%"
      initialDimension={{ width: 600, height: 240 }}
    >
      <BarChart
        data={points}
        // Hidden from assistive technology (text alternative beside it), so it must not be focusable either (axe aria-hidden-focus).
        accessibilityLayer={false}
        margin={{ top: 8, right: 8, bottom: 0, left: 0 }}
      >
        <CartesianGrid vertical={false} stroke="var(--border)" />
        <XAxis
          dataKey="bucket_start"
          tickFormatter={shortDay}
          tickLine={false}
          axisLine={false}
          minTickGap={24}
          stroke="var(--muted-foreground)"
          fontSize={12}
        />
        <YAxis
          tickFormatter={(cents: number) => formatUsd(cents)}
          tickLine={false}
          axisLine={false}
          width={72}
          stroke="var(--muted-foreground)"
          fontSize={12}
        />
        <Tooltip
          cursor={{ fill: "var(--accent)" }}
          labelFormatter={(label) => shortDay(String(label))}
          formatter={(value) => [formatUsd(Number(value)), "Revenue"]}
          contentStyle={{
            background: "var(--popover)",
            color: "var(--popover-foreground)",
            border: "1px solid var(--border)",
            borderRadius: "0.75rem",
          }}
        />
        <Bar
          dataKey="revenue_cents"
          fill="var(--primary)"
          radius={[4, 4, 0, 0]}
        />
      </BarChart>
    </ResponsiveContainer>
  );
}
