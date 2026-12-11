import { useQuery } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowDown, ArrowUp, Search, X } from "lucide-react";
import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import { Bar, BarChart, CartesianGrid, Cell, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { api } from "@/api/client";
import { Kpi, PALETTE, Ring, StackBar, Tile } from "@/components/bi";
import { TrendLine } from "@/components/TrendLine";
import { ErrorNote, Spinner } from "@/components/ui";
import { dateTime, money } from "@/lib/format";

/** One row per tender; every chart on this page is computed from these rows in the browser. */
export interface Row {
  id: string; title: string; reference: string; buyer: string; source: string; type: string; sector: string; location: string;
  procedure: string; status: string; deadline: string | null; published: string | null; bid_security: number | null;
  estimated_value: number | null; requirements: number; has_documents: boolean;
}
type Dimension = "source" | "type" | "sector" | "location" | "procedure" | "buyer" | "week" | "state";
type Filters = Partial<Record<Dimension, string[]>>;

export const SOURCE_SHORT: Record<string, string> = { "PPRA EPMS (Pakistan)": "PPRA", "World Bank procurement notices": "World Bank", "TED (EU public procurement)": "TED (EU)" };
export const DAY = 86_400_000;
export const SOURCE_COLORS: Record<string, string> = { "PPRA EPMS (Pakistan)": PALETTE[0], "World Bank procurement notices": PALETTE[1], "TED (EU public procurement)": PALETTE[2], "Published on TENDEROS": PALETTE[6] };
const WINDOWS: [string, number | null][] = [["7 days", 7], ["14 days", 14], ["30 days", 30], ["All open", null]];

export const weekOf = (iso: string | null) => {
  if (!iso) return "No deadline";
  const date = new Date(iso);
  const monday = new Date(date.getTime() - ((date.getDay() + 6) % 7) * DAY);
  return monday.toLocaleDateString("en-GB", { day: "2-digit", month: "short" });
};
const stateOf = (row: Row) => (row.requirements > 0 ? "Analysed" : row.has_documents ? "Ready to analyse" : "No document");
const valueOf = (row: Row, dimension: Dimension) => (dimension === "week" ? weekOf(row.deadline) : dimension === "state" ? stateOf(row) : row[dimension]);

function group(rows: Row[], dimension: Dimension) {
  const counts = new Map<string, number>();
  for (const row of rows) counts.set(valueOf(row, dimension), (counts.get(valueOf(row, dimension)) ?? 0) + 1);
  return [...counts].map(([name, count]) => ({ name, count })).sort((a, b) => b.count - a.count);
}

/** Ranked bars. Clicking a bar filters every other visual on the page by that value. */
function BarTile({ rows, dimension, filters, toggle, color, limit = 8, label }: {
  rows: Row[]; dimension: Dimension; filters: Filters; toggle: (dimension: Dimension, value: string) => void; color: string; limit?: number;
  label?: (name: string) => string;
}) {
  const groups = group(rows, dimension).slice(0, limit);
  const max = Math.max(...groups.map((g) => g.count), 1);
  const active = filters[dimension] ?? [];
  if (!groups.length) return <p className="py-6 text-center text-xs text-slate-400">No tenders match the filters</p>;
  return (
    <ul className="space-y-1.5">
      {groups.map((g) => {
        const selected = active.includes(g.name);
        return (
          <li key={g.name}>
            <button type="button" onClick={() => toggle(dimension, g.name)} title={`${g.name}: ${g.count}. Click to filter.`}
              className={clsx("group grid w-full grid-cols-[minmax(0,44%)_1fr_2.4rem] items-center gap-3 rounded-md px-1.5 py-1.5 text-left text-[13px] hover:bg-slate-50",
                active.length > 0 && !selected && "opacity-40")}>
              <span className={clsx("truncate", selected ? "font-semibold text-slate-900" : "text-slate-600")}>{label ? label(g.name) : g.name}</span>
              <span className="h-4 rounded bg-slate-100"><span className="block h-full rounded" style={{ width: `${Math.max((g.count / max) * 100, 2)}%`, background: color }} /></span>
              <span className="text-right font-semibold tabular-nums text-slate-800">{g.count}</span>
            </button>
          </li>
        );
      })}
    </ul>
  );
}

/** Sector by procurement type: the darker the cell, the more open tenders. Click a cell to filter by both. */
function Matrix({ rows, filters, setFilters }: { rows: Row[]; filters: Filters; setFilters: (next: Filters) => void }) {
  const sectors = group(rows.filter((r) => r.sector !== "Not stated"), "sector").slice(0, 9).map((g) => g.name);
  const types = group(rows, "type").slice(0, 6).map((g) => g.name);
  const count = (sector: string, type: string) => rows.filter((r) => r.sector === sector && r.type === type).length;
  const max = Math.max(1, ...sectors.flatMap((s) => types.map((t) => count(s, t))));
  if (!sectors.length) return <p className="py-6 text-center text-xs text-slate-400">No sector is stated for the tenders in view</p>;
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-separate border-spacing-1 text-[12.5px]">
        <thead><tr><th />{types.map((t) => <th key={t} className="px-1 pb-1 text-left font-medium text-slate-500">{t}</th>)}<th className="px-1 pb-1 text-right font-medium text-slate-500">Total</th></tr></thead>
        <tbody>
          {sectors.map((sector) => (
            <tr key={sector}>
              <th className="max-w-[180px] truncate pr-3 text-left font-medium text-slate-600">{sector}</th>
              {types.map((type) => {
                const n = count(sector, type);
                const alpha = n ? 0.15 + (n / max) * 0.85 : 0;
                return (
                  <td key={type} className="p-0">
                    <button type="button" disabled={!n} onClick={() => setFilters({ ...filters, sector: [sector], type: [type] })} title={`${sector} · ${type}: ${n}`}
                      className="grid h-9 w-full min-w-[52px] place-items-center rounded text-[13px] font-semibold tabular-nums"
                      style={{ background: n ? `rgba(37,125,224,${alpha})` : "#f8fafc", color: alpha > 0.55 ? "#fff" : "#1e293b" }}>{n || ""}</button>
                  </td>
                );
              })}
              <td className="pl-1 text-right font-semibold tabular-nums text-slate-800">{rows.filter((r) => r.sector === sector).length}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

type SortKey = "deadline" | "title" | "buyer" | "source" | "type" | "location" | "bid_security" | "requirements";

function TenderTable({ rows }: { rows: Row[] }) {
  const [sort, setSort] = useState<{ key: SortKey; desc: boolean }>({ key: "deadline", desc: false });
  const sorted = useMemo(() => [...rows].sort((a, b) => {
    const x = a[sort.key] ?? "", y = b[sort.key] ?? "";
    const order = typeof x === "number" || typeof y === "number" ? Number(x) - Number(y) : String(x).localeCompare(String(y));
    return sort.desc ? -order : order;
  }), [rows, sort]);
  const head = (key: SortKey, label: string, right?: boolean) => (
    <th className={clsx("sticky top-0 bg-slate-50 px-5 py-3 text-[12.5px] font-semibold text-slate-600", right ? "text-right" : "text-left")}>
      <button type="button" className="inline-flex items-center gap-1 hover:text-slate-900" onClick={() => setSort((s) => ({ key, desc: s.key === key ? !s.desc : false }))}>
        {label}{sort.key === key && (sort.desc ? <ArrowDown className="h-3 w-3" /> : <ArrowUp className="h-3 w-3" />)}
      </button>
    </th>
  );
  const now = Date.now();
  return (
    <div className="max-h-[520px] overflow-auto">
      <table className="w-full text-[13px]">
        <thead><tr className="border-b border-slate-200">
          {head("deadline", "Closes")}{head("title", "Tender")}{head("buyer", "Buyer")}{head("source", "Source")}{head("type", "Type")}{head("location", "Location")}
          {head("bid_security", "Bid security", true)}{head("requirements", "Requirements", true)}
        </tr></thead>
        <tbody>
          {sorted.slice(0, 300).map((r) => {
            const days = r.deadline ? Math.floor((new Date(r.deadline).getTime() - now) / DAY) : null;
            return (
              <tr key={r.id} className="border-b border-slate-100 hover:bg-blue-50/50">
                <td className="whitespace-nowrap px-5 py-3 tabular-nums">
                  <span className={clsx("mr-1.5 inline-block w-9 rounded px-1 text-center text-[11px] font-semibold", days == null ? "bg-slate-100 text-slate-500" : days <= 7 ? "bg-rose-100 text-rose-700" : days <= 14 ? "bg-amber-100 text-amber-700" : "bg-slate-100 text-slate-600")}>{days == null ? "-" : `${days}d`}</span>
                  {dateTime(r.deadline, false)}
                </td>
                <td className="max-w-[340px] px-5 py-3"><Link to={`/app/workbench/${r.id}`} className="block truncate font-medium text-slate-900 hover:text-blue-700" title={r.title}>{r.title}</Link><span className="font-mono text-[10.5px] text-slate-400">{r.reference}</span></td>
                <td className="max-w-[220px] truncate px-5 py-3 text-slate-600" title={r.buyer}>{r.buyer}</td>
                <td className="whitespace-nowrap px-5 py-3 text-slate-600">{SOURCE_SHORT[r.source] ?? r.source}</td>
                <td className="whitespace-nowrap px-5 py-3 text-slate-600">{r.type}</td>
                <td className="whitespace-nowrap px-5 py-3 text-slate-600">{r.location}</td>
                <td className="whitespace-nowrap px-5 py-3 text-right tabular-nums text-slate-700">{r.bid_security ? money(r.bid_security) : ""}</td>
                <td className="px-5 py-3 text-right tabular-nums">{r.requirements ? <span className="font-semibold text-emerald-700">{r.requirements}</span> : <span className="text-slate-300">-</span>}</td>
              </tr>
            );
          })}
        </tbody>
      </table>
    </div>
  );
}

export const useTenderRows = () => useQuery({ queryKey: ["analytics", "tenders"], queryFn: () => api.get<Row[]>("/analytics/tenders"), refetchInterval: 60_000 });

export default function MarketBI() {
  const { data, isLoading, error } = useTenderRows();
  const [filters, setFilters] = useState<Filters>({});
  const [windowDays, setWindowDays] = useState<number | null>(null);
  const [text, setText] = useState("");

  const toggle = (dimension: Dimension, value: string) => setFilters((current) => {
    const values = current[dimension] ?? [];
    const next = values.includes(value) ? values.filter((v) => v !== value) : [...values, value];
    return { ...current, [dimension]: next.length ? next : undefined };
  });

  const base = useMemo(() => {
    const now = Date.now();
    const needle = text.trim().toLowerCase();
    return (data ?? []).filter((r) => r.deadline && new Date(r.deadline).getTime() > now
      && (windowDays == null || new Date(r.deadline).getTime() <= now + windowDays * DAY)
      && (!needle || `${r.title} ${r.buyer} ${r.reference}`.toLowerCase().includes(needle)));
  }, [data, windowDays, text]);

  /** Rows matching every active filter, optionally ignoring one dimension so its own chart keeps all its bars. */
  const rowsFor = (except?: Dimension) => base.filter((row) =>
    (Object.entries(filters) as [Dimension, string[] | undefined][]).every(([dimension, values]) => dimension === except || !values?.length || values.includes(valueOf(row, dimension))));
  const rows = rowsFor();

  if (isLoading) return <Spinner />;
  if (!data) return <ErrorNote error={error} />;

  const now = Date.now();
  const chips = (Object.entries(filters) as [Dimension, string[] | undefined][]).flatMap(([dimension, values]) => (values ?? []).map((value) => ({ dimension, value })));
  const weeks = (() => {
    const all = rowsFor("week");
    return Array.from({ length: 8 }, (_, i) => {
      const anchor = new Date(now + i * 7 * DAY);
      const name = weekOf(anchor.toISOString());
      return { name, count: all.filter((r) => weekOf(r.deadline) === name).length };
    });
  })();
  const securities = rows.map((r) => r.bid_security).filter((v): v is number => !!v).sort((a, b) => a - b);
  const median = securities.length ? securities[Math.floor(securities.length / 2)] : null;
  const activeWeeks = filters.week ?? [];
  const published = Array.from({ length: 14 }, (_, i) => {
    const day = new Date(now - (13 - i) * DAY);
    const key = day.toDateString();
    return { name: day.toLocaleDateString("en-GB", { day: "2-digit", month: "short" }), count: (data ?? []).filter((r) => r.published && new Date(r.published).toDateString() === key).length };
  });

  return (
    <div className="text-slate-800">
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <h1 className="mr-2">Market Intelligence</h1>
        <label className="relative">
          <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-slate-400" />
          <input value={text} onChange={(e) => setText(e.target.value)} placeholder="Search title, buyer, reference" aria-label="Search"
            className="h-9 w-72 rounded-lg border border-slate-300 bg-white pl-8 pr-3 text-[13px] focus:border-blue-500 focus:outline-none" />
        </label>
        <div className="flex h-9 overflow-hidden rounded-lg border border-slate-300 bg-white text-[13px]" role="group" aria-label="Closing within">
          {WINDOWS.map(([label, days]) => (
            <button key={label} type="button" onClick={() => setWindowDays(days)}
              className={clsx("border-r border-slate-200 px-3.5 last:border-0", windowDays === days ? "bg-blue-600 font-semibold text-white" : "text-slate-600 hover:bg-slate-50")}>{label}</button>
          ))}
        </div>
        {chips.map(({ dimension, value }) => (
          <button key={`${dimension}:${value}`} type="button" onClick={() => toggle(dimension, value)}
            className="inline-flex h-9 items-center gap-1.5 rounded-lg bg-blue-600 px-3 text-[13px] font-medium text-white hover:bg-blue-700">
            {dimension === "week" ? `Week of ${value}` : SOURCE_SHORT[value] ?? value}<X className="h-3 w-3" />
          </button>
        ))}
        {(chips.length > 0 || text || windowDays != null) && (
          <button type="button" onClick={() => { setFilters({}); setText(""); setWindowDays(null); }} className="text-[13px] font-medium text-blue-700 hover:underline">Clear all</button>
        )}
        <span className="ml-auto text-[12.5px] text-slate-500">{rows.length} of {base.length} open tenders · click any bar, cell or column to filter</span>
      </div>

      <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">
        <Kpi color={PALETTE[0]} label="Open tenders" value={rows.length} sub={`${data.length} notices on file`} />
        <Kpi color={PALETTE[7]} label="Closing in 7 days" value={rows.filter((r) => new Date(r.deadline!).getTime() <= now + 7 * DAY).length} sub="Act now" />
        <Kpi color={PALETTE[3]} label="Closing in 8 to 14 days" value={rows.filter((r) => { const t = new Date(r.deadline!).getTime(); return t > now + 7 * DAY && t <= now + 14 * DAY; }).length} />
        <Kpi color={PALETTE[2]} label="Buyers" value={new Set(rows.map((r) => r.buyer)).size} sub={`${new Set(rows.map((r) => r.source)).size} sources`} />
        <Kpi color={PALETTE[6]} label="Analysed" value={rows.filter((r) => r.requirements > 0).length} sub={`${rows.filter((r) => r.has_documents && !r.requirements).length} ready to analyse`} />
        <Kpi color={PALETTE[1]} label="Median bid security" value={median ? money(median).replace("PKR ", "") : "-"} sub={median ? `PKR, ${securities.length} tenders state one` : "Not stated in view"} />
      </div>

      <div className="mt-4 grid gap-4 xl:grid-cols-12">
        <Tile title="Tenders closing per week" note="next 8 weeks" className="xl:col-span-6">
          <div className="h-[260px]">
            <ResponsiveContainer>
              <BarChart data={weeks} margin={{ top: 18, right: 4, left: -22, bottom: 0 }} barCategoryGap="30%">
                <CartesianGrid vertical={false} stroke="#eef2f7" />
                <XAxis dataKey="name" tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={{ stroke: "#e2e8f0" }} />
                <YAxis allowDecimals={false} tick={{ fontSize: 12, fill: "#64748b" }} tickLine={false} axisLine={false} />
                <Tooltip cursor={{ fill: "rgba(37,125,224,.08)" }} formatter={(value: number) => [value, "Tenders closing"]} labelFormatter={(label) => `Week of ${label}`} contentStyle={{ fontSize: 12.5, borderRadius: 8 }} />
                <Bar dataKey="count" radius={[4, 4, 0, 0]} maxBarSize={48} label={{ position: "top", fontSize: 12, fill: "#334155" }} onClick={(entry: { name?: string }) => entry.name && toggle("week", entry.name)} cursor="pointer">
                  {weeks.map((w, i) => <Cell key={w.name} fill={i === 0 ? PALETTE[7] : i === 1 ? PALETTE[3] : PALETTE[0]} fillOpacity={activeWeeks.length && !activeWeeks.includes(w.name) ? 0.3 : 1} />)}
                </Bar>
              </BarChart>
            </ResponsiveContainer>
          </div>
        </Tile>
        <Tile title="By source" note="click a segment to filter" className="xl:col-span-3">
          <Ring centerLabel="Open" active={filters.source} onPick={(name) => toggle("source", name)}
            items={group(rowsFor("source"), "source").map((g) => ({ ...g, label: SOURCE_SHORT[g.name] ?? g.name, color: SOURCE_COLORS[g.name] }))} />
        </Tile>
        <Tile title="By procurement type" className="xl:col-span-3"><BarTile rows={rowsFor("type")} dimension="type" filters={filters} toggle={toggle} color={PALETTE[1]} limit={7} /></Tile>

        <Tile title="Readiness in TENDEROS" note="analysed tenders have a requirements register" className="xl:col-span-12">
          <StackBar active={filters.state} onPick={(name) => toggle("state", name)}
            items={["Analysed", "Ready to analyse", "No document"].map((name) => ({ name, count: rowsFor("state").filter((r) => stateOf(r) === name).length, color: { Analysed: "#0e9f6e", "Ready to analyse": PALETTE[0], "No document": "#94a3b8" }[name] }))} />
        </Tile>

        <Tile title="Sector by procurement type" note="open tenders" className="xl:col-span-6"><Matrix rows={rows} filters={filters} setFilters={setFilters} /></Tile>
        <Tile title="By location" className="xl:col-span-3"><BarTile rows={rowsFor("location")} dimension="location" filters={filters} toggle={toggle} color={PALETTE[6]} limit={8} /></Tile>
        <Tile title="By procedure" className="xl:col-span-3">
          <Ring stacked centerLabel="Open" size={132} active={filters.procedure} onPick={(name) => toggle("procedure", name)} items={group(rowsFor("procedure"), "procedure").slice(0, 6)} />
        </Tile>

        <Tile title="New notices" note="published per day, last 14 days" className="xl:col-span-6"><TrendLine data={published} unit="Notices published" /></Tile>
        <Tile title="Top buyers" note="agencies with the most open tenders" className="xl:col-span-6">
          <BarTile rows={rowsFor("buyer")} dimension="buyer" filters={filters} toggle={toggle} color={PALETTE[2]} limit={7} />
        </Tile>

        <Tile title="Tenders" note={`${Math.min(rows.length, 300)} shown · click a header to sort`} className="xl:col-span-12" flush><TenderTable rows={rows} /></Tile>
      </div>
    </div>
  );
}
