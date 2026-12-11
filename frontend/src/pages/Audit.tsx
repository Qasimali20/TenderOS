import { keepPreviousData, useQuery } from "@tanstack/react-query";
import { Fragment, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "@/api/client";
import { Kpi, KpiStrip, PALETTE } from "@/components/bi";
import { Card, Empty, ErrorNote, KeyValues, PageHeader, Spinner, StatusBadge, Tabs } from "@/components/ui";
import { dateTime, ROLE_LABEL, titleCase } from "@/lib/format";
import type { AuditEvent } from "@/types";

interface ApprovalRow {
  id: string; gate: string; object_type: string; object_id: string; decision: string; requested_by: string | null;
  approved_by: string | null; note: string | null; requested_at: string | null; decided_at: string | null;
}

function AuditTrail() {
  const [eventType, setEventType] = useState("");
  const [outcome, setOutcome] = useState("");
  const [open, setOpen] = useState<number | null>(null);
  const params = new URLSearchParams({ limit: "200", ...(eventType && { event_type: eventType.trim().toUpperCase() }), ...(outcome && { outcome }) });
  const events = useQuery({ queryKey: ["audit", eventType, outcome], queryFn: () => api.get<AuditEvent[]>(`/audit?${params}`), placeholderData: keepPreviousData });
  const types = [...new Set((events.data ?? []).map((e) => e.event_type))].sort();

  return (
    <Card flush title="Audit trail" action={<>
      <input list="audit-types" className="input h-8 w-64" placeholder="Event type, e.g. BIDS_OPENED" aria-label="Event type" value={eventType} onChange={(e) => setEventType(e.target.value)} />
      <datalist id="audit-types">{types.map((t) => <option key={t} value={t} />)}</datalist>
      <select className="input h-8 w-36" aria-label="Outcome" value={outcome} onChange={(e) => setOutcome(e.target.value)}>
        <option value="">Any outcome</option><option value="success">Success</option><option value="denied">Denied</option>
      </select>
    </>}>
      {events.isLoading ? <Spinner /> : events.error ? <div className="p-4"><ErrorNote error={events.error} /></div> : events.data?.length ? (
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-line bg-slate-50"><tr>
              <th className="th">Time</th><th className="th">Event</th><th className="th">Actor</th><th className="th">Object</th><th className="th">Outcome</th><th className="th" />
            </tr></thead>
            <tbody className="divide-y divide-line">
              {events.data.map((e) => (
                <Fragment key={e.id}>
                  <tr className="cursor-pointer hover:bg-slate-50" onClick={() => setOpen(open === e.id ? null : e.id)}>
                    <td className="td whitespace-nowrap text-xs tabular-nums text-ink-soft">{dateTime(e.timestamp)}</td>
                    <td className="td font-mono text-xs font-medium">{e.event_type}</td>
                    <td className="td"><div>{e.actor_name ?? "System"}</div>{e.actor_role && <div className="text-xs text-ink-faint">{ROLE_LABEL[e.actor_role] ?? e.actor_role}</div>}</td>
                    <td className="td"><div>{titleCase(e.object_type)}</div><div className="font-mono text-[11px] text-ink-faint">{e.object_id}</div></td>
                    <td className="td"><StatusBadge status={e.outcome} /></td>
                    <td className="td text-xs text-brand-600">{open === e.id ? "Hide" : "Details"}</td>
                  </tr>
                  {open === e.id && (
                    <tr className="bg-slate-50"><td colSpan={6} className="px-4 py-3">
                      <KeyValues data={e.metadata} />
                      {e.workflow_run_id && <Link to={`/app/agents/${e.workflow_run_id}`} className="mt-2 inline-block text-xs font-medium text-brand-600 hover:underline">Open the workflow run that produced this event</Link>}
                    </td></tr>
                  )}
                </Fragment>
              ))}
            </tbody>
          </table>
        </div>
      ) : <Empty title="No audit events match" />}
    </Card>
  );
}

function Approvals() {
  const approvals = useQuery({ queryKey: ["approvals"], queryFn: () => api.get<ApprovalRow[]>("/approvals") });
  if (approvals.isLoading) return <Spinner />;
  return (
    <Card flush title="Human approval gates">
      {approvals.error ? <div className="p-4"><ErrorNote error={approvals.error} /></div> : approvals.data?.length ? (
        <table className="w-full">
          <thead className="border-b border-line bg-slate-50"><tr>
            <th className="th">Gate</th><th className="th">Object</th><th className="th">Decision</th><th className="th">Decided by</th><th className="th">Requested</th><th className="th">Decided</th><th className="th">Note</th>
          </tr></thead>
          <tbody className="divide-y divide-line">
            {approvals.data.map((a) => (
              <tr key={a.id}>
                <td className="td font-medium">{titleCase(a.gate)}</td>
                <td className="td"><div>{titleCase(a.object_type)}</div><div className="font-mono text-[11px] text-ink-faint">{a.object_id}</div></td>
                <td className="td"><StatusBadge status={a.decision} /></td>
                <td className="td">{a.approved_by ?? "-"}</td>
                <td className="td whitespace-nowrap text-xs text-ink-soft">{dateTime(a.requested_at)}</td>
                <td className="td whitespace-nowrap text-xs text-ink-soft">{dateTime(a.decided_at)}</td>
                <td className="td text-ink-soft">{a.note ?? ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      ) : <Empty title="No approval gates recorded">Gates appear when a tender, rubric, amendment, bid opening or evaluation needs a decision.</Empty>}
    </Card>
  );
}

export default function Audit() {
  const [tab, setTab] = useState<"trail" | "approvals">("trail");
  const recent = useQuery({ queryKey: ["audit", "summary"], queryFn: () => api.get<AuditEvent[]>("/audit?limit=500") });
  const gates = useQuery({ queryKey: ["approvals"], queryFn: () => api.get<ApprovalRow[]>("/approvals") });
  const events = recent.data ?? [];
  const today = new Date().toDateString();
  return (
    <>
      <PageHeader title="Audit & Reports" subtitle="The audit log is append-only: the database rejects updates and deletes. You see your organisation's events, and that others acted on your objects, not who they were." />
      <div className="mb-4"><KpiStrip>
        <Kpi color={PALETTE[0]} label="Events recorded" value={events.length === 500 ? "500+" : events.length} sub="Most recent 500" />
        <Kpi color={PALETTE[2]} label="Today" value={events.filter((e) => new Date(e.timestamp).toDateString() === today).length} />
        <Kpi color={PALETTE[7]} label="Denied attempts" value={events.filter((e) => e.outcome === "denied").length} sub="Refused by access rules" />
        <Kpi color={PALETTE[6]} label="People acting" value={new Set(events.map((e) => e.actor_name).filter(Boolean)).size} />
        <Kpi color={PALETTE[3]} label="Approvals pending" value={(gates.data ?? []).filter((g) => g.decision === "pending").length} />
        <Kpi color={PALETTE[1]} label="Approvals decided" value={(gates.data ?? []).filter((g) => g.decision !== "pending").length} />
      </KpiStrip></div>
      <Tabs value={tab} onChange={setTab} tabs={[{ key: "trail", label: "Audit trail" }, { key: "approvals", label: "Human approvals" }]} />
      <div className="mt-4">{tab === "trail" ? <AuditTrail /> : <Approvals />}</div>
      <p className="mt-3 text-xs text-ink-faint">Evaluation reports are exported from the Authority Evaluation Room. Bid packages are exported from the Supplier Bid Studio.</p>
    </>
  );
}
