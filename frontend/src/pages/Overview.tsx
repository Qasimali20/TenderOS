import { useQuery } from "@tanstack/react-query";
import { ArrowRight, Check } from "lucide-react";
import { Link } from "react-router-dom";

import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { Bars, cell, cellHead, DaysBadge, Funnel, Kpi, KpiStrip, PageBar, PALETTE, Ring, StackBar, statusItems, Tile } from "@/components/bi";
import { ErrorNote, Spinner, StatusBadge } from "@/components/ui";
import { WeekColumns } from "@/components/WeekColumns";
import { dateTime, titleCase } from "@/lib/format";
import { DAY, SOURCE_COLORS, SOURCE_SHORT, useTenderRows, weekOf } from "@/pages/MarketBI";
import type { Profile, WorkflowRun } from "@/types";

interface OverviewData {
  active_tenders: number; tenders_by_status: Record<string, number>;
  upcoming_deadlines: { id: string; title: string; reference_number: string; deadline: string; days_left: number; status: string }[];
  recent_workflows: WorkflowRun[];
  matched_opportunities?: Record<string, number>; bids_in_preparation?: number; bids_lodged?: number; stale_bids?: number;
  open_compliance_gaps?: number; evidence_items?: number; evidence_expiring?: number;
  sealed_bids?: number; bids_awaiting_evaluation?: number; bids_evaluated?: number;
  pending_approvals?: { gate: string; object_type: string; object_id: string; requested_at: string }[];
}
interface Workspace {
  compliance_by_status?: Record<string, number>; bids_by_status?: Record<string, number>; relevance?: Record<string, number>;
  evidence_validity?: Record<string, number>; tenders_by_status?: Record<string, number>;
  bids_by_tender?: { tender_id: string; title: string; count: number }[]; requirements_by_type?: { name: string; count: number }[];
}
interface Step { done: boolean; title: string; to: string }

const COMPLIANCE = ["compliant", "not_applicable", "requires_verification", "partially_compliant", "missing", "expired", "conflicting"];
const count = <T,>(rows: T[], key: (row: T) => string) => {
  const map = new Map<string, number>();
  for (const row of rows) map.set(key(row), (map.get(key(row)) ?? 0) + 1);
  return [...map].map(([name, n]) => ({ name, count: n })).sort((a, b) => b.count - a.count);
};

function GettingStarted({ steps }: { steps: Step[] }) {
  const next = steps.findIndex((s) => !s.done);
  if (next === -1) return null;
  return (
    <div className="mb-4 flex flex-wrap items-center gap-x-6 gap-y-2 rounded-lg border border-blue-200 bg-blue-50 px-5 py-3 text-[13px]">
      <span className="font-semibold text-blue-900">Getting started</span>
      {steps.map((step, index) => (
        <span key={step.title} className="inline-flex items-center gap-2">
          <span className={`grid h-5 w-5 place-items-center rounded-full text-[11px] font-semibold ${step.done ? "bg-emerald-500 text-white" : index === next ? "bg-blue-600 text-white" : "bg-white text-slate-500 ring-1 ring-slate-300"}`}>{step.done ? <Check className="h-3 w-3" /> : index + 1}</span>
          {index === next ? <Link to={step.to} className="inline-flex items-center gap-1 font-semibold text-blue-700 hover:underline">{step.title}<ArrowRight className="h-3.5 w-3.5" /></Link>
            : <span className={step.done ? "text-slate-500 line-through" : "text-slate-600"}>{step.title}</span>}
        </span>
      ))}
    </div>
  );
}

export default function Overview() {
  const { me, isSupplier, isAuthority } = useSession();
  const { data, isLoading, error } = useQuery({ queryKey: ["overview"], queryFn: () => api.get<OverviewData>("/overview"), refetchInterval: 20_000 });
  const tenders = useTenderRows();
  const workspace = useQuery({ queryKey: ["analytics", "workspace"], queryFn: () => api.get<Workspace>("/analytics/workspace"), refetchInterval: 30_000 });
  const funnel = useQuery({ queryKey: ["analytics", "funnel"], queryFn: () => api.get<{ stages: { name: string; count: number }[] }>("/analytics/funnel"), refetchInterval: 60_000 });
  const profile = useQuery({ queryKey: ["profile"], queryFn: () => api.get<Profile | null>("/supplier/profile"), enabled: isSupplier });
  if (isLoading) return <Spinner />;
  if (!data) return <ErrorNote error={error} />;

  const now = Date.now();
  const w = workspace.data ?? {};
  const open = (tenders.data ?? []).filter((r) => r.deadline && new Date(r.deadline).getTime() > now);
  const within = (days: number) => open.filter((r) => new Date(r.deadline!).getTime() <= now + days * DAY).length;
  const weeks = Array.from({ length: 8 }, (_, i) => {
    const name = weekOf(new Date(now + i * 7 * DAY).toISOString());
    return { name, count: open.filter((r) => weekOf(r.deadline) === name).length };
  });
  const matched = Object.values(data.matched_opportunities ?? {}).reduce((a, b) => a + b, 0);
  const tenderCount = Object.values(data.tenders_by_status).reduce((a, b) => a + b, 0);
  const assessed = Object.keys(w.compliance_by_status ?? {}).length > 0;
  const p = profile.data;
  const steps: Step[] = isSupplier ? [
    { done: !!p && p.categories.length > 0 && p.capabilities.length > 0 && p.locations.length > 0, title: "Complete your company profile", to: "/app/organisation" },
    { done: (data.evidence_items ?? 0) > 0, title: "Upload your evidence", to: "/app/organisation" },
    { done: matched > 0, title: "Match open tenders", to: "/app/discovery" },
    { done: assessed, title: "Assess a tender", to: "/app/bid-studio" },
  ] : isAuthority ? [
    { done: tenderCount > 0, title: "Create a tender", to: "/app/discovery" },
    { done: tenderCount > 0 && (data.tenders_by_status.draft ?? 0) < tenderCount, title: "Analyse and approve", to: "/app/workbench" },
    { done: data.active_tenders > 0, title: "Publish", to: "/app/workbench" },
    { done: (data.bids_evaluated ?? 0) + (data.bids_awaiting_evaluation ?? 0) > 0, title: "Open and evaluate bids", to: "/app/evaluation" },
  ] : [];
  const stages = funnel.data?.stages ?? [];

  return (
    <>
      <PageBar title="Overview" right={`${me.organization_name} · ${me.name}`} />
      <GettingStarted steps={steps} />
      <KpiStrip>
        <Kpi color={PALETTE[0]} label="Open tenders" value={open.length} sub={`${tenders.data?.length ?? 0} notices on file`} />
        <Kpi color={PALETTE[7]} label="Closing in 7 days" value={within(7)} sub="Act now" />
        {isSupplier && <>
          <Kpi color={PALETTE[2]} label="Matched to our profile" value={matched} sub={`${data.matched_opportunities?.high ?? 0} high relevance`} />
          <Kpi color={PALETTE[6]} label="Bids in preparation" value={data.bids_in_preparation ?? 0} sub={`${data.bids_lodged ?? 0} lodged${data.stale_bids ? ` · ${data.stale_bids} hit by an amendment` : ""}`} />
          <Kpi color={PALETTE[1]} label="Open compliance gaps" value={data.open_compliance_gaps ?? 0} sub="Missing, expired, partial" />
          <Kpi color={PALETTE[3]} label="Evidence documents" value={data.evidence_items ?? 0} sub={`${data.evidence_expiring ?? 0} expired or expiring`} />
        </>}
        {isAuthority && <>
          <Kpi color={PALETTE[2]} label="Our tenders" value={tenderCount} sub={`${data.active_tenders} published or in evaluation`} />
          <Kpi color={PALETTE[6]} label="Sealed bids received" value={data.sealed_bids ?? 0} sub="Withheld until opening" />
          <Kpi color={PALETTE[1]} label="Awaiting evaluation" value={data.bids_awaiting_evaluation ?? 0} sub={`${data.bids_evaluated ?? 0} evaluated`} />
          <Kpi color={PALETTE[3]} label="Waiting for a decision" value={data.pending_approvals?.length ?? 0} sub="Human approval gates" />
        </>}
        {!isSupplier && !isAuthority && <>
          <Kpi color={PALETTE[3]} label="Closing in 8 to 14 days" value={within(14) - within(7)} />
          <Kpi color={PALETTE[2]} label="Buyers" value={new Set(open.map((r) => r.buyer)).size} sub={`${new Set(open.map((r) => r.source)).size} sources`} />
          <Kpi color={PALETTE[6]} label="Analysed" value={open.filter((r) => r.requirements > 0).length} sub={`${open.filter((r) => r.has_documents && !r.requirements).length} ready to analyse`} />
          <Kpi color={PALETTE[1]} label="Agent runs" value={data.recent_workflows.length} sub="Most recent" />
        </>}
      </KpiStrip>

      <div className="mt-4 grid gap-4 xl:grid-cols-12">
        <Tile title="Tenders closing per week" note="next 8 weeks" className="xl:col-span-6" action={<Link to="/app/insights" className="font-semibold text-blue-700 hover:underline">Market Intelligence</Link>}>
          {tenders.isLoading ? <Spinner /> : <WeekColumns data={weeks} unit="Tenders closing" urgent />}
        </Tile>
        <Tile title="Closing soonest" className="xl:col-span-6" flush>
          <table className="w-full">
            <tbody>
              {data.upcoming_deadlines.slice(0, 6).map((t) => (
                <tr key={t.id} className="border-t border-slate-100 hover:bg-blue-50/50">
                  <td className={`${cell} w-16`}><DaysBadge days={t.days_left} /></td>
                  <td className={`${cell} w-full max-w-0`}><Link to={`/app/workbench/${t.id}`} className="block truncate font-medium text-slate-900 hover:text-blue-700">{t.title}</Link><span className="font-mono text-[11px] text-slate-400">{t.reference_number}</span></td>
                  <td className={`${cell} whitespace-nowrap text-right text-slate-500`}>{dateTime(t.deadline, false)}</td>
                </tr>
              ))}
              {!data.upcoming_deadlines.length && <tr><td className="px-5 py-8 text-center text-[12.5px] text-slate-400">No upcoming deadlines</td></tr>}
            </tbody>
          </table>
        </Tile>

        {isSupplier && <>
          <Tile title="Our compliance position" note="assessed requirements" className="xl:col-span-4" action={<Link to="/app/bid-studio" className="font-semibold text-blue-700 hover:underline">Bid Studio</Link>}>
            <Ring centerLabel="Checked" items={statusItems(w.compliance_by_status, COMPLIANCE, titleCase)} /></Tile>
          <Tile title="Our bids" note="by status" className="xl:col-span-4"><Bars items={statusItems(w.bids_by_status, ["draft", "approved_by_supplier", "submitted_sealed", "opened", "evaluated"], titleCase)} empty="No bids started" /></Tile>
          <Tile title="Evidence validity" className="xl:col-span-4"><StackBar items={statusItems(w.evidence_validity, ["valid", "expiring", "expired", "no_expiry"], (k) => ({ valid: "Valid", expiring: "Expiring within 60 days", expired: "Expired", no_expiry: "No expiry date" }[k] ?? k))} /></Tile>
        </>}
        {isAuthority && <>
          <Tile title="Our tender pipeline" note="by stage" className="xl:col-span-4"><Ring centerLabel="Tenders" items={statusItems(w.tenders_by_status, ["draft", "analyzed", "published", "bids_opened", "evaluated", "closed"], titleCase)} /></Tile>
          <Tile title="Bids received" note="per tender" className="xl:col-span-4"><Bars color={PALETTE[6]} items={(w.bids_by_tender ?? []).map((b) => ({ name: b.title, count: b.count }))} limit={7} empty="No bids received" /></Tile>
          <Tile title="Waiting for a human decision" className="xl:col-span-4" flush>
            <table className="w-full"><tbody>
              {(data.pending_approvals ?? []).slice(0, 6).map((a, i) => <tr key={i} className="border-t border-slate-100"><td className={`${cell} font-medium`}>{titleCase(a.gate)}</td><td className={`${cell} text-right text-slate-500`}>{dateTime(a.requested_at)}</td></tr>)}
              {!data.pending_approvals?.length && <tr><td className="px-5 py-8 text-center text-[12.5px] text-slate-400">Nothing is waiting for approval</td></tr>}
            </tbody></table>
          </Tile>
        </>}
        {!isSupplier && !isAuthority && <>
          <Tile title="By source" note="open tenders" className="xl:col-span-4"><Ring centerLabel="Open" items={count(open, (r) => r.source).map((g) => ({ ...g, label: SOURCE_SHORT[g.name] ?? g.name, color: SOURCE_COLORS[g.name] }))} /></Tile>
          <Tile title="By procurement type" className="xl:col-span-4"><Bars color={PALETTE[1]} items={count(open, (r) => r.type)} limit={6} /></Tile>
          <Tile title="By location" className="xl:col-span-4"><Bars color={PALETTE[6]} items={count(open, (r) => r.location)} limit={6} /></Tile>
        </>}

        <Tile title="From notice to bid" note="how far work has progressed" className="xl:col-span-5">
          <Funnel stages={stages} />
        </Tile>
        <Tile title="Agent activity" className="xl:col-span-7" flush action={<Link to="/app/agents" className="font-semibold text-blue-700 hover:underline">Agent Control Center</Link>}>
          <table className="w-full">
            <thead><tr className="border-b border-slate-100"><th className={cellHead}>Run</th><th className={cellHead}>Workflow</th><th className={cellHead}>Started</th><th className={`${cellHead} text-right`}>Status</th></tr></thead>
            <tbody>
              {data.recent_workflows.slice(0, 6).map((r) => (
                <tr key={r.id} className="border-t border-slate-100 hover:bg-blue-50/50">
                  <td className={`${cell} w-full max-w-0`}><Link to={`/app/agents/${r.id}`} className="block truncate font-medium text-slate-900 hover:text-blue-700">{r.title}</Link></td>
                  <td className={`${cell} whitespace-nowrap text-slate-600`}>{titleCase(r.workflow_type)}</td>
                  <td className={`${cell} whitespace-nowrap text-slate-500`}>{dateTime(r.started_at)}</td>
                  <td className={`${cell} text-right`}><StatusBadge status={r.status} /></td>
                </tr>
              ))}
              {!data.recent_workflows.length && <tr><td colSpan={4} className="px-5 py-8 text-center text-[12.5px] text-slate-400">No agent workflows yet</td></tr>}
            </tbody>
          </table>
        </Tile>
      </div>
    </>
  );
}
