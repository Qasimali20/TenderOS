import clsx from "clsx";
import type { ReactNode } from "react";

/** The dense dashboard kit: tiles, KPI cards and click-to-filter ranked bars, shared by every workspace page. */
export const PALETTE = ["#257de0", "#f47230", "#00b894", "#f2a600", "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"];
export const STATE_COLOR: Record<string, string> = {
  compliant: "#0e9f6e", not_applicable: "#94a3b8", requires_verification: "#d97706", partially_compliant: "#f59e0b",
  missing: "#e11d48", expired: "#be123c", conflicting: "#9f1239", valid: "#0e9f6e", expiring: "#d97706", no_expiry: "#94a3b8",
  draft: "#94a3b8", analyzed: "#6a4ce2", published: "#257de0", bids_opened: "#f2a600", evaluated: "#0e9f6e", closed: "#64748b",
  approved_by_supplier: "#257de0", submitted_sealed: "#6a4ce2", opened: "#f2a600", high: "#0e9f6e", medium: "#257de0", low: "#94a3b8",
};

export function Tile({ title, note, children, className, flush, action }: {
  title: ReactNode; note?: ReactNode; children: ReactNode; className?: string; flush?: boolean; action?: ReactNode;
}) {
  return (
    <section className={clsx("flex min-h-0 min-w-0 flex-col rounded-lg border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,27,45,.04)]", className)}>
      <header className="flex flex-wrap items-center justify-between gap-x-3 gap-y-1 px-5 pb-1 pt-4">
        <h2 className="min-w-0 truncate text-[14px] font-semibold text-slate-800">{title}</h2>
        <span className="flex max-w-full flex-wrap items-center gap-2 text-[12px] text-slate-400 sm:shrink-0">{note}{action}</span>
      </header>
      <div className={clsx("min-h-0 flex-1", flush ? "overflow-x-auto pt-2" : "px-5 pb-5 pt-3")}>{children}</div>
    </section>
  );
}

export function Kpi({ label, value, sub, color = PALETTE[0] }: { label: string; value: ReactNode; sub?: ReactNode; color?: string }) {
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,27,45,.04)]" style={{ borderLeft: `4px solid ${color}` }}>
      <div className="truncate text-[12.5px] font-medium text-slate-500">{label}</div>
      <div className="mt-1 text-[28px] font-semibold leading-8 tracking-[-0.02em] tabular-nums text-slate-900">{value}</div>
      {sub && <div className="mt-1 truncate text-[12px] text-slate-400">{sub}</div>}
    </div>
  );
}

export const KpiStrip = ({ children }: { children: ReactNode }) => <div className="grid grid-cols-2 gap-4 md:grid-cols-3 xl:grid-cols-6">{children}</div>;

export interface BarItem { name: string; count: number; label?: string; color?: string; hint?: string }

/** Ranked bars with the value at the end of each row. With `onPick`, a row is a filter toggle. */
export function Bars({ items, color = PALETTE[0], active = [], onPick, limit, empty = "Nothing to show yet", format }: {
  items: BarItem[]; color?: string; active?: string[]; onPick?: (name: string) => void; limit?: number; empty?: string;
  format?: (value: number) => string;
}) {
  const shown = limit ? items.slice(0, limit) : items;
  if (!shown.length) return <p className="py-6 text-center text-[12.5px] text-slate-400">{empty}</p>;
  const max = Math.max(...shown.map((item) => item.count), 1);
  return (
    <ul className="space-y-1.5">
      {shown.map((item) => {
        const selected = active.includes(item.name);
        const row = (
          <>
            <span className={clsx("truncate", selected ? "font-semibold text-slate-900" : "text-slate-600")}>{item.label ?? item.name}{item.hint && <span className="ml-1.5 text-[11.5px] text-slate-400">{item.hint}</span>}</span>
            <span className="h-4 rounded bg-slate-100"><span className="block h-full rounded" style={{ width: `${Math.max((item.count / max) * 100, item.count ? 2 : 0)}%`, background: item.color ?? color }} /></span>
            <span className="text-right font-semibold tabular-nums text-slate-800">{format ? format(item.count) : item.count}</span>
          </>
        );
        const layout = clsx("grid w-full grid-cols-[minmax(0,44%)_1fr_2.6rem] items-center gap-3 rounded-md px-1.5 py-1.5 text-left text-[13px]", active.length > 0 && !selected && "opacity-40");
        return (
          <li key={item.name}>
            {onPick ? <button type="button" onClick={() => onPick(item.name)} title={`${item.label ?? item.name}: ${item.count}. Click to filter.`} className={clsx(layout, "hover:bg-slate-50")}>{row}</button>
              : <div className={layout} title={`${item.label ?? item.name}: ${item.count}`}>{row}</div>}
          </li>
        );
      })}
    </ul>
  );
}

/** Turns a status-to-count record into bar items in a fixed order, with each status in its own colour. */
export const statusItems = (record: Record<string, number> | undefined, order: string[], label: (key: string) => string): BarItem[] =>
  order.filter((key) => record?.[key]).map((key) => ({ name: key, label: label(key), count: record![key], color: STATE_COLOR[key] }));

export function PageBar({ title, children, right }: { title: ReactNode; children?: ReactNode; right?: ReactNode }) {
  return (
    <div className="mb-5 flex flex-wrap items-center gap-3">
      <h1 className="mr-2">{title}</h1>
      {children}
      {right && <span className="ml-auto text-[12.5px] text-slate-500">{right}</span>}
    </div>
  );
}

/** Small helper for compact tables inside tiles. */
export const cellHead = "px-5 py-2.5 text-left text-[12px] font-semibold text-slate-500";
export const cell = "px-5 py-2.5 text-[13px]";

export function DaysBadge({ days }: { days: number | null }) {
  return (
    <span className={clsx("inline-block w-10 rounded px-1 py-0.5 text-center text-[11.5px] font-semibold tabular-nums",
      days == null ? "bg-slate-100 text-slate-500" : days <= 7 ? "bg-rose-100 text-rose-700" : days <= 14 ? "bg-amber-100 text-amber-700" : "bg-slate-100 text-slate-600")}>
      {days == null ? "-" : `${days}d`}
    </span>
  );
}

/** A compact ring for shares of a whole. Segments and legend rows are filter toggles when `onPick` is given. */
export function Ring({ items, active = [], onPick, centerLabel = "Total", size = 148, stacked }: {
  items: BarItem[]; active?: string[]; onPick?: (name: string) => void; centerLabel?: string; size?: number;
  /** Put the legend under the ring instead of beside it, for narrow tiles with long names. */
  stacked?: boolean;
}) {
  const shown = items.filter((item) => item.count > 0);
  const total = shown.reduce((sum, item) => sum + item.count, 0);
  if (!total) return <p className="py-6 text-center text-[12.5px] text-slate-400">Nothing to show yet</p>;
  const radius = 42, stroke = 15, circumference = 2 * Math.PI * radius;
  let offset = 0;
  const colorOf = (item: BarItem, index: number) => item.color ?? PALETTE[index % PALETTE.length];
  return (
    <div className={clsx("flex items-center gap-5", stacked ? "flex-col items-stretch" : "flex-wrap")}>
      <svg viewBox="0 0 120 120" style={{ width: size, height: size }} className={clsx("shrink-0 -rotate-90", stacked && "mx-auto")} role="img" aria-label={shown.map((i) => `${i.label ?? i.name} ${i.count}`).join(", ")}>
        <circle cx="60" cy="60" r={radius} fill="none" stroke="#f1f5f9" strokeWidth={stroke} />
        {shown.map((item, index) => {
          const length = (item.count / total) * circumference;
          const gap = shown.length > 1 ? 2 : 0;
          const segment = (
            <circle key={item.name} cx="60" cy="60" r={radius} fill="none" stroke={colorOf(item, index)} strokeWidth={stroke}
              strokeDasharray={`${Math.max(length - gap, 0.5)} ${circumference}`} strokeDashoffset={-offset}
              opacity={active.length && !active.includes(item.name) ? 0.25 : 1} className={onPick ? "cursor-pointer" : undefined} onClick={() => onPick?.(item.name)}>
              <title>{`${item.label ?? item.name}: ${item.count} (${Math.round((item.count / total) * 100)}%)`}</title>
            </circle>
          );
          offset += length;
          return segment;
        })}
        <g className="rotate-90" style={{ transformOrigin: "60px 60px" }}>
          <text x="60" y="60" textAnchor="middle" fontSize="20" fontWeight="600" fill="#0f172a">{total}</text>
          <text x="60" y="74" textAnchor="middle" fontSize="8" fill="#94a3b8" letterSpacing="0.6">{centerLabel.toUpperCase()}</text>
        </g>
      </svg>
      <ul className="min-w-[130px] flex-1 space-y-1">
        {shown.map((item, index) => {
          const selected = active.includes(item.name);
          const body = (
            <>
              <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: colorOf(item, index) }} />
              <span className={clsx("min-w-0 flex-1 truncate", selected ? "font-semibold text-slate-900" : "text-slate-600")}>{item.label ?? item.name}</span>
              <span className="font-semibold tabular-nums text-slate-800">{item.count}</span>
              <span className="w-9 text-right text-[11.5px] tabular-nums text-slate-400">{Math.round((item.count / total) * 100)}%</span>
            </>
          );
          const layout = clsx("flex w-full items-center gap-2 rounded-md px-1.5 py-1 text-left text-[13px]", active.length > 0 && !selected && "opacity-40");
          return <li key={item.name}>{onPick ? <button type="button" onClick={() => onPick(item.name)} className={clsx(layout, "hover:bg-slate-50")}>{body}</button> : <div className={layout}>{body}</div>}</li>;
        })}
      </ul>
    </div>
  );
}

/** One full-width bar split into coloured parts, with a legend carrying the numbers. For a mix of states. */
export function StackBar({ items, active = [], onPick }: { items: BarItem[]; active?: string[]; onPick?: (name: string) => void }) {
  const shown = items.filter((item) => item.count > 0);
  const total = shown.reduce((sum, item) => sum + item.count, 0);
  if (!total) return <p className="py-6 text-center text-[12.5px] text-slate-400">Nothing to show yet</p>;
  const colorOf = (item: BarItem, index: number) => item.color ?? PALETTE[index % PALETTE.length];
  return (
    <div>
      <div className="flex h-7 gap-[3px] overflow-hidden rounded-md">
        {shown.map((item, index) => (
          <button key={item.name} type="button" disabled={!onPick} onClick={() => onPick?.(item.name)} title={`${item.label ?? item.name}: ${item.count}`}
            className="grid min-w-[6px] place-items-center text-[12px] font-semibold text-white" style={{ flex: item.count, background: colorOf(item, index), opacity: active.length && !active.includes(item.name) ? 0.3 : 1 }}>
            {item.count / total > 0.07 ? item.count : ""}
          </button>
        ))}
      </div>
      <ul className="mt-3 flex flex-wrap gap-x-5 gap-y-1.5 text-[13px]">
        {shown.map((item, index) => (
          <li key={item.name} className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-sm" style={{ background: colorOf(item, index) }} />
            <span className="text-slate-600">{item.label ?? item.name}</span>
            <span className="font-semibold tabular-nums text-slate-800">{item.count}</span>
            <span className="text-[11.5px] tabular-nums text-slate-400">{Math.round((item.count / total) * 100)}%</span>
          </li>
        ))}
      </ul>
    </div>
  );
}

/** Stages drawn as a narrowing funnel, each with its count and the share carried over from the stage before. */
export function Funnel({ stages }: { stages: { name: string; count: number }[] }) {
  if (!stages.length || !stages[0].count) return <p className="py-6 text-center text-[12.5px] text-slate-400">Nothing to show yet</p>;
  const top = Math.max(...stages.map((s) => s.count), 1);
  const widths = stages.map((s) => Math.max((s.count / top) * 100, 10));
  const row = 44;
  return (
    <div className="grid grid-cols-[minmax(0,11rem)_1fr_4.5rem] items-stretch gap-x-4 text-[13px]">
      <ul>{stages.map((s) => <li key={s.name} className="flex items-center truncate text-slate-600" style={{ height: row }}>{s.name}</li>)}</ul>
      <svg viewBox={`0 0 100 ${stages.length * row}`} preserveAspectRatio="none" style={{ height: stages.length * row, width: "100%" }} aria-hidden="true">
        {stages.map((s, index) => {
          const current = widths[index], next = widths[index + 1] ?? current * 0.82;
          const y = index * row;
          return <polygon key={s.name} fill={PALETTE[[0, 6, 2, 3, 1][index % 5]]}
            points={`${50 - current / 2},${y + 2} ${50 + current / 2},${y + 2} ${50 + next / 2},${y + row - 2} ${50 - next / 2},${y + row - 2}`} />;
        })}
      </svg>
      <ul>{stages.map((s, index) => (
        <li key={s.name} className="flex items-center justify-end gap-2 tabular-nums" style={{ height: row }}>
          <span className="font-semibold text-slate-800">{s.count}</span>
          <span className="w-9 text-right text-[11.5px] text-slate-400">{index && stages[index - 1].count ? `${Math.round((s.count / stages[index - 1].count) * 100)}%` : ""}</span>
        </li>))}</ul>
    </div>
  );
}

/** A percentage drawn as a half-dial. */
export function Dial({ value, label, color = PALETTE[2] }: { value: number | null; label: string; color?: string }) {
  const pct = Math.max(0, Math.min(100, value ?? 0));
  const arc = Math.PI * 40;
  return (
    <div className="text-center">
      <svg viewBox="0 0 100 58" className="mx-auto w-full max-w-[190px]" role="img" aria-label={`${label}: ${value == null ? "no data" : `${Math.round(pct)}%`}`}>
        <path d="M10,50 A40,40 0 0 1 90,50" fill="none" stroke="#f1f5f9" strokeWidth="11" strokeLinecap="round" />
        {value != null && <path d="M10,50 A40,40 0 0 1 90,50" fill="none" stroke={color} strokeWidth="11" strokeLinecap="round" strokeDasharray={`${(pct / 100) * arc} ${arc}`} />}
        <text x="50" y="48" textAnchor="middle" fontSize="17" fontWeight="600" fill="#0f172a">{value == null ? "-" : `${Math.round(pct)}%`}</text>
      </svg>
      <div className="mt-1 text-[12.5px] text-slate-500">{label}</div>
    </div>
  );
}
