import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { PALETTE } from "@/components/bi";

/** Columns for an ordered run of buckets, values written on top. The first two can be flagged as urgent. */
export function WeekColumns({ data, height = 260, unit, urgent, color = PALETTE[0], active = [], onPick, stackedKey }: {
  data: { name: string; count: number; other?: number }[]; height?: number; unit: string; urgent?: boolean; color?: string;
  active?: string[]; onPick?: (name: string) => void; stackedKey?: { label: string; color: string };
}) {
  return (
    <div style={{ height }}>
      <ResponsiveContainer>
        <BarChart data={data} margin={{ top: 18, right: 4, left: -22, bottom: 0 }} barCategoryGap="30%">
          <CartesianGrid vertical={false} stroke="#eef2f7" />
          <XAxis dataKey="name" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={{ stroke: "#e2e8f0" }} interval="preserveStartEnd" />
          <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
          <Tooltip cursor={{ fill: "rgba(37,125,224,.08)" }} formatter={(value: number, name) => [value, name === "other" ? stackedKey?.label : unit]} contentStyle={{ fontSize: 12.5, borderRadius: 8 }} />
          <Bar dataKey="count" stackId="s" radius={stackedKey ? 0 : [4, 4, 0, 0]} maxBarSize={48} label={stackedKey ? undefined : { position: "top", fontSize: 12, fill: "#334155" }}
            onClick={(entry: { name?: string }) => entry.name && onPick?.(entry.name)} cursor={onPick ? "pointer" : undefined}>
            {data.map((row, index) => <Cell key={row.name} fill={urgent && index === 0 ? PALETTE[7] : urgent && index === 1 ? PALETTE[3] : color} fillOpacity={active.length && !active.includes(row.name) ? 0.3 : 1} />)}
          </Bar>
          {stackedKey && <Bar dataKey="other" stackId="s" fill={stackedKey.color} radius={[4, 4, 0, 0]} maxBarSize={48} />}
        </BarChart>
      </ResponsiveContainer>
    </div>
  );
}
