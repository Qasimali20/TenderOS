import { CalendarClock, ExternalLink } from "lucide-react";
import type { ReactNode } from "react";

import { Badge, StatusBadge } from "@/components/ui";
import { dateTime, daysLeft, money } from "@/lib/format";
import type { Tender, TenderDetail } from "@/types";

/** Tender identity strip shared by the workbench and both workspaces: switcher, key facts, and the page's actions. */
export function TenderHeader({ tender, tenders, onSelect, actions }: {
  tender: TenderDetail; tenders: Tender[]; onSelect: (id: string) => void; actions?: ReactNode;
}) {
  const left = tender.deadline ? daysLeft(tender.deadline) : "";
  const facts: [string, ReactNode][] = [
    ["Closes", <span key="c" className="inline-flex items-center gap-1.5"><CalendarClock className="h-3.5 w-3.5 text-slate-400" />{dateTime(tender.deadline)}
      {left && <span className={`rounded px-1.5 py-0.5 text-[11px] font-semibold ${left === "closed" ? "bg-slate-100 text-slate-500" : "bg-emerald-50 text-emerald-700"}`}>{left}</span>}</span>],
    ["Estimated value", money(tender.estimated_value)],
    ...(tender.bid_security != null ? [["Bid security", money(tender.bid_security)] as [string, ReactNode]] : []),
    ...(tender.procedure ? [["Procedure", tender.procedure] as [string, ReactNode]] : []),
    ...(tender.source_url ? [["Source", <a key="s" href={tender.source_url} target="_blank" rel="noreferrer noopener" className="inline-flex items-center gap-1 font-medium text-blue-700 hover:underline">{tender.source_name ?? "Source"}<ExternalLink className="h-3.5 w-3.5" /></a>] as [string, ReactNode]] : []),
  ];
  return (
    <div className="mb-4 rounded-lg border border-slate-200 bg-white shadow-[0_1px_2px_rgba(15,27,45,.04)]" style={{ borderLeft: "4px solid #257de0" }}>
      <div className="flex flex-wrap items-start justify-between gap-x-4 gap-y-2 px-5 pt-4">
        <div className="min-w-0 flex-[1_1_16rem]">
          <select aria-label="Switch tender" value={tender.id} onChange={(e) => onSelect(e.target.value)}
            className="mb-1 w-auto max-w-full cursor-pointer sm:max-w-md truncate rounded border-0 bg-slate-100 py-0.5 pl-2 pr-7 font-mono text-[11.5px] text-slate-600 hover:bg-slate-200 focus:ring-0">
            {tenders.map((t) => <option key={t.id} value={t.id}>{t.reference_number} · {t.title.slice(0, 80)}</option>)}
          </select>
          <h1 className="text-[20px] leading-7 max-sm:line-clamp-3 sm:truncate" title={tender.title}>{tender.title}</h1>
          <div className="truncate text-[13px] text-slate-500">{tender.buyer_name}</div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <Badge tone="blue">{tender.provenance === "real_public" ? "Public notice" : "Published on TENDEROS"}</Badge>
          <StatusBadge status={tender.status} />
          <Badge tone={tender.current_version > 1 ? "amber" : "slate"}>Version {tender.current_version}</Badge>
        </div>
      </div>
      <dl className="flex flex-wrap gap-x-10 gap-y-2 px-5 pb-4 pt-3 text-[13px]">
        {facts.map(([label, value]) => <div key={label}><dt className="text-[11.5px] text-slate-400">{label}</dt><dd className="mt-0.5 font-medium text-slate-800">{value}</dd></div>)}
      </dl>
      {actions && <div className="flex flex-wrap items-center gap-2 border-t border-slate-100 px-5 py-3">{actions}</div>}
    </div>
  );
}
