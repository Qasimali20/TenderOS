import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { api, auth } from "@/api/client";
import { cell, cellHead, Kpi, KpiStrip, PageBar, PALETTE, Tile } from "@/components/bi";
import { Button, ErrorNote, Spinner, StatusBadge } from "@/components/ui";
import { dateTime, titleCase } from "@/lib/format";

export interface Verification {
  id: string; name: string; organization_type: string; verification_status: string; registration_number: string | null;
  verification_note: string | null; verification_document_id: string | null; requested_at: string | null; verified_at: string | null;
  created_at: string; users?: number; contact?: { name: string; email: string } | null;
}
export const VERIFICATION_LABEL: Record<string, string> = { unverified: "Not verified", pending: "Awaiting review", verified: "Verified", rejected: "Not accepted" };
export const VERIFICATION_TONE: Record<string, string> = { unverified: "draft", pending: "waiting_human", verified: "approved", rejected: "rejected" };

/** Platform administrators review who each registered organisation is before it can deal with others. */
export default function Organisations() {
  const queryClient = useQueryClient();
  const [notes, setNotes] = useState<Record<string, string>>({});
  const rows = useQuery({ queryKey: ["admin-organizations"], queryFn: () => api.get<Verification[]>("/admin/organizations"), refetchInterval: 30_000 });
  const decide = useMutation({
    mutationFn: ({ id, decision }: { id: string; decision: "verified" | "rejected" }) => api.post(`/admin/organizations/${id}/verification`, { decision, note: notes[id] || null }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["admin-organizations"] }),
  });
  if (rows.isLoading) return <Spinner />;
  const data = rows.data ?? [];
  const countOf = (status: string) => data.filter((o) => o.verification_status === status).length;
  return (
    <>
      <PageBar title="Organisations" right="Verified organisations can publish tenders and lodge bids. Others can only work privately." />
      <KpiStrip>
        <Kpi color={PALETTE[0]} label="Registered" value={data.length} sub={`${data.filter((o) => o.organization_type === "supplier").length} suppliers · ${data.filter((o) => o.organization_type === "authority").length} authorities`} />
        <Kpi color={PALETTE[3]} label="Awaiting review" value={countOf("pending")} sub="Submitted their documents" />
        <Kpi color={PALETTE[2]} label="Verified" value={countOf("verified")} />
        <Kpi color={PALETTE[7]} label="Not accepted" value={countOf("rejected")} />
        <Kpi color={PALETTE[6]} label="Not yet submitted" value={countOf("unverified")} />
        <Kpi color={PALETTE[1]} label="Users" value={data.reduce((sum, o) => sum + (o.users ?? 0), 0)} />
      </KpiStrip>
      <div className="mt-4"><ErrorNote error={decide.error ?? rows.error} /></div>
      <Tile flush title="Verification queue" note="awaiting review first" className="mt-4">
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead><tr className="border-b border-slate-100">
              <th className={cellHead}>Organisation</th><th className={cellHead}>Type</th><th className={cellHead}>Contact</th><th className={cellHead}>Registration no.</th>
              <th className={cellHead}>Document</th><th className={cellHead}>Status</th><th className={cellHead}>Decision</th>
            </tr></thead>
            <tbody>
              {data.map((o) => (
                <tr key={o.id} className="border-t border-slate-100 align-top">
                  <td className={cell}><div className="font-medium text-slate-900">{o.name}</div><div className="text-[12px] text-slate-400">Registered {dateTime(o.created_at, false)} · {o.users} user{o.users === 1 ? "" : "s"}</div></td>
                  <td className={`${cell} text-slate-600`}>{titleCase(o.organization_type)}</td>
                  <td className={cell}>{o.contact ? <><div>{o.contact.name}</div><div className="text-[12px] text-slate-400">{o.contact.email}</div></> : "-"}</td>
                  <td className={`${cell} font-mono text-[12.5px]`}>{o.registration_number ?? <span className="font-sans text-slate-400">Not submitted</span>}</td>
                  <td className={cell}>{o.verification_document_id
                    ? <a className="font-medium text-blue-700 hover:underline" href={`/api/documents/${o.verification_document_id}/download?access_token=${encodeURIComponent(auth.token ?? "")}`}>Download</a>
                    : <span className="text-slate-400">None</span>}{o.requested_at && <div className="text-[12px] text-slate-400">sent {dateTime(o.requested_at)}</div>}</td>
                  <td className={cell}><StatusBadge status={VERIFICATION_TONE[o.verification_status]} label={VERIFICATION_LABEL[o.verification_status] ?? o.verification_status} />
                    {o.verification_note && <div className="mt-1 max-w-[220px] text-[12px] text-slate-500">{o.verification_note}</div>}</td>
                  <td className={cell}>
                    <div className="flex min-w-[300px] flex-wrap gap-1.5">
                      <input className="input h-8 flex-1" placeholder="Note (required to reject)" aria-label={`Note for ${o.name}`} value={notes[o.id] ?? ""} onChange={(e) => setNotes((n) => ({ ...n, [o.id]: e.target.value }))} />
                      <Button size="sm" variant="primary" disabled={o.verification_status === "verified"} loading={decide.isPending && decide.variables?.id === o.id && decide.variables.decision === "verified"} onClick={() => decide.mutate({ id: o.id, decision: "verified" })}>Verify</Button>
                      <Button size="sm" disabled={!notes[o.id]?.trim()} loading={decide.isPending && decide.variables?.id === o.id && decide.variables.decision === "rejected"} onClick={() => decide.mutate({ id: o.id, decision: "rejected" })}>Reject</Button>
                    </div>
                  </td>
                </tr>
              ))}
              {!data.length && <tr><td colSpan={7} className="px-5 py-10 text-center text-[12.5px] text-slate-400">No organisations have registered yet</td></tr>}
            </tbody>
          </table>
        </div>
      </Tile>
    </>
  );
}
