import { useId } from "react";
import { Area, AreaChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { PALETTE } from "@/components/bi";

/** A filled line for a series over time. */
export function TrendLine({ data, unit, height = 220, color = PALETTE[2] }: { data: { name: string; count: number }[]; unit: string; height?: number; color?: string }) {
  const id = useId().replace(/:/g, "");
  return (
    <div style={{ height }}>
      <ResponsiveContainer>
        <AreaChart data={data} margin={{ top: 10, right: 6, left: -22, bottom: 0 }}>
          <defs><linearGradient id={id} x1="0" y1="0" x2="0" y2="1"><stop offset="0%" stopColor={color} stopOpacity={0.3} /><stop offset="100%" stopColor={color} stopOpacity={0} /></linearGradient></defs>
          <CartesianGrid vertical={false} stroke="#eef2f7" />
          <XAxis dataKey="name" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={{ stroke: "#e2e8f0" }} interval="preserveStartEnd" />
          <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
          <Tooltip formatter={(value: number) => [value, unit]} contentStyle={{ fontSize: 12.5, borderRadius: 8 }} />
          <Area type="monotone" dataKey="count" stroke={color} strokeWidth={2.5} fill={`url(#${id})`} dot={{ r: 3, fill: "#fff", stroke: color, strokeWidth: 2 }} activeDot={{ r: 5 }} />
        </AreaChart>
      </ResponsiveContainer>
    </div>
  );
}
