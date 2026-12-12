import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ArrowRight, FileDiff, Upload } from "lucide-react";
import { useRef, useState } from "react";
import { Link } from "react-router-dom";

import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { EvidenceRefs } from "@/components/PageViewer";
import { Badge, Banner, Button, Card, Empty, ErrorNote, KeyValues, Spinner, Stat, StatusBadge } from "@/components/ui";
import { useDemoGuide } from "@/components/DemoGuide";
import { WorkflowLive } from "@/components/WorkflowLive";
import { dateTime } from "@/lib/format";
import type { Amendment, AuditEvent, Change, TenderDetail, Transition, WorkflowRun } from "@/types";

type Started = Amendment & { workflow?: WorkflowRun };
const AFFECTED = [["tender"], ["tenders"], ["requirements"], ["rubric"], ["evaluation"], ["compliance"], ["bid"], ["my-bids"], ["overview"], ["audit"], ["amendments"], ["amendment-impact"]];

export function TransitionRow({ change }: { change: Transition }) {
  return (
    <li className="px-3 py-2">
      <div className="flex flex-wrap items-center gap-2">
        <span className="font-mono text-xs font-semibold">{change.req_key}</span>
        <StatusBadge status={change.before} /><ArrowRight className="h-3.5 w-3.5 text-ink-faint" /><StatusBadge status={change.after} />
      </div>
      {change.rationale && <p className="mt-1 text-[13px] text-ink-soft">{change.rationale}</p>}
      {change.previous_rationale && <p className="mt-0.5 text-xs text-ink-faint">Previous version: {change.previous_rationale}</p>}
    </li>
  );
}

function ChangeCard({ change, documentId }: { change: Change; documentId: string }) {
  return (
    <li className="rounded-md border border-line p-3">
      <div className="flex flex-wrap items-center gap-2">
        <StatusBadge status={change.change_type} label={change.change_type === "deadline" ? "Deadline change" : `Requirement ${change.change_type}`} />
        {change.req_key && <span className="font-mono text-xs font-semibold">{change.req_key}</span>}
        <Badge tone={change.citation_verified ? "green" : "amber"}>{change.citation_verified ? "Citation verified in amendment text" : "Citation not verified"}</Badge>
      </div>
      {change.change_type === "deadline" ? (
        <p className="mt-2">{dateTime(change.old_deadline)} <ArrowRight className="inline h-3.5 w-3.5 text-ink-faint" /> <strong>{dateTime(change.new_deadline)}</strong></p>
      ) : change.diff?.length ? (
        <p className="mt-2 leading-6">
          {change.diff.map((op, i) => (
            <span key={i} className={clsx(op.op === "delete" && "rounded bg-rose-100 text-rose-800 line-through", op.op === "insert" && "rounded bg-emerald-100 font-medium text-emerald-900")}>{op.text}{" "}</span>
          ))}
        </p>
      ) : (
        <div className="mt-2 grid gap-2 md:grid-cols-2">
          {change.old_text && <div><div className="label">Version before</div><p className="rounded bg-rose-50 px-2 py-1">{change.old_text}</p></div>}
          {(change.new_text ?? change.new_description) && <div><div className="label">Version after</div><p className="rounded bg-emerald-50 px-2 py-1">{change.new_text ?? change.new_description}</p></div>}
        </div>
      )}
      <p className="mt-2 text-[13px] text-ink-soft"><span className="font-medium text-ink">Effect on bidders:</span> {change.semantic_impact}</p>
      {(change.rule_before || change.rule_after) && (
        <div className="mt-2 grid gap-2 text-xs md:grid-cols-2">
          <div className="rounded bg-slate-50 p-2"><div className="label mb-1">Machine-checked rule before</div><KeyValues data={change.rule_before} /></div>
          <div className="rounded bg-slate-50 p-2"><div className="label mb-1">Machine-checked rule after</div><KeyValues data={change.rule_after} /></div>
        </div>
      )}
      <div className="mt-2 flex items-center gap-2 text-xs text-ink-faint">Stated in the amendment:
        <EvidenceRefs refs={[{ document_id: documentId, page: change.amendment_page, title: "Amendment", excerpt: change.amendment_excerpt }]} />
      </div>
    </li>
  );
}

function AmendmentDetail({ amendment, tender, workflowId, onStarted, onDone }: {
  amendment: Amendment; tender: TenderDetail; workflowId: string | null; onStarted: (a: Started) => void; onDone: () => void;
}) {
  const { can } = useSession();
  const owner = tender.is_owner;
  const [note, setNote] = useState("");
  const impact = useQuery({
    queryKey: ["amendment-impact", amendment.id, amendment.status],
    queryFn: () => api.get<{ status: string; preview?: Record<string, unknown> }>(`/amendments/${amendment.id}/impact`),
    enabled: owner && amendment.status === "analyzed",
  });
  const history = useQuery({
    queryKey: ["audit", "tender", tender.id], enabled: can("audit:read"),
    queryFn: () => api.get<AuditEvent[]>(`/audit?object_id=${tender.id}&limit=100`),
    select: (rows) => rows.filter((e) => /AMEND|VERSION|REASSESS|STALE/.test(e.event_type)),
  });
  const decide = useMutation({
    mutationFn: (decision: "approved" | "rejected") => api.post<Started>(`/amendments/${amendment.id}/approve`, { decision, note: note || null }),
    onSuccess: onStarted,
  });
  const changes = amendment.change_set.changes ?? [];
  const reassessment = amendment.impact.reassessment;
  const preview = impact.data?.preview;

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex flex-wrap items-center gap-2">
          <h2>{amendment.title}</h2>
          <StatusBadge status={amendment.status} />
        </div>
        <span className="text-xs text-ink-faint">
          Based on version {amendment.base_version}{amendment.resulting_version ? ` · created version ${amendment.resulting_version}` : ""}
        </span>
      </div>
      <WorkflowLive workflowId={workflowId} onDone={onDone} />

      {amendment.change_set.summary && <p className="text-ink-soft">{amendment.change_set.summary}</p>}
      {!!amendment.change_set.warnings?.length && <Banner tone="red">{amendment.change_set.warnings.join(" ")}</Banner>}
      {changes.length > 0 ? (
        <div>
          <div className="label mb-2">Proposed change set · {changes.length} change{changes.length === 1 ? "" : "s"}</div>
          <ul className="space-y-2">{changes.map((c) => <ChangeCard key={c.id} change={c} documentId={amendment.source_document_id} />)}</ul>
        </div>
      ) : amendment.status === "uploaded" && !workflowId && <p className="text-ink-faint">The amendment has not been analysed yet.</p>}

      {preview && (
        <div>
          <div className="label mb-2">Impact if approved (counts only, no supplier identities)</div>
          <div className="grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
            <Stat label="Requirements affected" value={(preview.affected_requirement_keys as string[]).length} hint={(preview.affected_requirement_keys as string[]).join(", ")} />
            <Stat label="Supplier checks to re-run" value={String(preview.supplier_assessments_to_recheck)} hint={`${preview.supplier_workspaces_with_assessments} supplier workspaces`} />
            <Stat label="Bids affected" value={Number(preview.bids_in_preparation) + Number(preview.bids_lodged_or_opened)} hint={`${preview.bids_lodged_or_opened} lodged or opened`} />
            <Stat label="Evaluation" value={preview.evaluation_will_be_marked_stale ? "Marked stale" : "None yet"} tone={preview.evaluation_will_be_marked_stale ? "amber" : undefined}
              hint={preview.rubric_requires_reapproval ? `Rubric criteria ${(preview.evaluation_criteria_affected as string[]).join(", ")} need re-approval` : "Rubric unchanged"} />
          </div>
        </div>
      )}

      {owner && amendment.status === "analyzed" && can("amendment:approve") && (
        <div className="rounded-md border border-amber-200 bg-amber-50 p-3">
          <div className="font-semibold text-amber-900">Human decision required</div>
          <p className="text-[13px] text-amber-900/80">Approving creates tender version {amendment.base_version + 1}, keeps version {amendment.base_version} unchanged, and re-checks only the affected requirements. Rejecting leaves the tender exactly as it is.</p>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <input className="input max-w-md" placeholder="Decision note (recorded in the audit trail)" aria-label="Decision note" value={note} onChange={(e) => setNote(e.target.value)} />
            <Button variant="primary" loading={decide.isPending && decide.variables === "approved"} onClick={() => decide.mutate("approved")}>Approve and propagate</Button>
            <Button loading={decide.isPending && decide.variables === "rejected"} onClick={() => decide.mutate("rejected")}>Reject</Button>
          </div>
          <div className="mt-2"><ErrorNote error={decide.error} /></div>
        </div>
      )}
      {owner && amendment.status === "analyzed" && !can("amendment:approve") && <Banner tone="blue">Waiting for a procurement officer or approver to decide on this change set.</Banner>}

      {reassessment && (
        <div>
          <div className="label mb-2">Reassessment result</div>
          <div className="grid gap-2 sm:grid-cols-3">
            <Stat label="Compliance checks re-run" value={reassessment.checks_rerun} hint="Only requirements touched by the change" />
            <div className="card px-4 py-3 sm:col-span-2">
              <div className="label">Status changes across supplier workspaces</div>
              <div className="mt-1.5 flex flex-wrap gap-1.5">
                {Object.entries(reassessment.supplier_status_transitions).map(([key, n]) => <Badge key={key} tone="amber">{n} × {key.replace(/_/g, " ").replace(/\s*->\s*/, " → ")}</Badge>)}
                {!Object.keys(reassessment.supplier_status_transitions).length && <span className="text-ink-faint">No status changed.</span>}
              </div>
            </div>
          </div>
          {reassessment.opened_bids.map((bid) => (
            <div key={bid.bid_id} className="mt-2 rounded-md border border-line">
              <div className="border-b border-line bg-slate-50 px-3 py-1.5 font-medium">{bid.supplier_name} · opened bid</div>
              {bid.changes.length
                ? <ul className="divide-y divide-line">{bid.changes.map((c) => <TransitionRow key={c.req_key} change={c} />)}</ul>
                : <p className="px-3 py-2 text-[13px] text-ink-soft">Re-checked against the new version: no status changed.</p>}
            </div>
          ))}
          <p className="mt-2 text-xs text-ink-faint">Results recorded under version {amendment.base_version} are kept and stay viewable. Lodged bids are never edited by the system.</p>
        </div>
      )}
      {!owner && amendment.status === "approved" && (
        <Banner tone="blue" action={<Link to={`/app/bid-studio/${tender.id}`}><Button size="sm" variant="primary">Open Bid Studio</Button></Link>}>
          Your compliance matrix was re-checked against version {amendment.resulting_version}. The Bid Studio shows each status before and after.
        </Banner>
      )}

      {!!history.data?.length && (
        <div>
          <div className="label mb-1">Audit history</div>
          <ul className="divide-y divide-line rounded-md border border-line text-xs">
            {history.data.map((e) => (
              <li key={e.id} className="flex flex-wrap items-center justify-between gap-2 px-3 py-1.5">
                <span><span className="font-mono font-medium">{e.event_type}</span> <span className="text-ink-soft">by {e.actor_name ?? "system"}</span></span>
                <span className="tabular-nums text-ink-faint">{dateTime(e.timestamp)}</span>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}

export function AmendmentPanel({ tender }: { tender: TenderDetail }) {
  const { can } = useSession();
  const queryClient = useQueryClient();
  const fileInput = useRef<HTMLInputElement>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [running, setRunning] = useState<{ amendmentId: string; workflowId: string } | null>(null);
  const amendments = useQuery({ queryKey: ["amendments", tender.id], queryFn: () => api.get<Amendment[]>(`/tenders/${tender.id}/amendments`) });

  const refreshAll = () => AFFECTED.forEach((queryKey) => queryClient.invalidateQueries({ queryKey }));
  const onStarted = (amendment: Started) => {
    setSelectedId(amendment.id);
    if (amendment.workflow) setRunning({ amendmentId: amendment.id, workflowId: amendment.workflow.id });
    refreshAll();
  };
  const upload = useMutation({
    mutationFn: (file: File) => {
      const form = new FormData();
      form.append("file", file);
      form.append("title", file.name.replace(/\.[^.]+$/, ""));
      return api.upload<Started>(`/tenders/${tender.id}/amendments`, form);
    },
    onSuccess: onStarted,
  });

  const demo = useDemoGuide();
  const sample = useMutation({ mutationFn: () => api.post<Started>("/demo/sample-amendment"), onSuccess: (a) => { onStarted(a); queryClient.invalidateQueries({ queryKey: ["demo-guide"] }); } });

  const rows = amendments.data ?? [];
  const selected = rows.find((a) => a.id === selectedId) ?? rows.at(-1);
  const canManage = tender.is_owner && can("amendment:manage");
  const amendable = !["draft", "analyzed"].includes(tender.status);

  return (
    <div className="space-y-4">
      {canManage && (
        <Card>
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex items-start gap-3">
              <span className="grid h-10 w-10 shrink-0 place-items-center rounded-md bg-brand-50 text-brand-600"><FileDiff className="h-5 w-5" /></span>
              <div>
                <h2>Issue an amendment</h2>
                <p className="max-w-2xl text-ink-soft">The amendment is compared with the current version. Agents propose a change set with citations, a person approves it, and only the affected checks are re-run. Earlier versions and results are kept.</p>
              </div>
            </div>
            <div className="flex flex-wrap gap-2">
              {demo.data?.demo && demo.data.tender_id === tender.id && !demo.data.amendment_status && (
                <Button variant="primary" icon={<FileDiff className="h-4 w-4" />} disabled={!amendable} loading={sample.isPending} onClick={() => sample.mutate()}>Load the sample amendment</Button>
              )}
              <Button variant={demo.data?.demo && !demo.data.amendment_status ? "secondary" : "primary"} icon={<Upload className="h-4 w-4" />} disabled={!amendable} loading={upload.isPending} onClick={() => fileInput.current?.click()}>Upload amendment</Button>
              <input ref={fileInput} type="file" hidden accept=".pdf,.docx" onChange={(e) => { const f = e.target.files?.[0]; if (f) upload.mutate(f); e.target.value = ""; }} />
            </div>
          </div>
          {!amendable && <p className="mt-2 text-xs text-ink-faint">Amendments apply to a published tender. Edit the draft directly until then.</p>}
          {demo.data?.demo && demo.data.tender_id === tender.id && !demo.data.amendment_status && (
            <p className="mt-2 text-xs text-ink-faint">The sample amendment raises the warranty from one year to three. It runs the same live analysis as an uploaded file, and nothing changes until you approve it.</p>
          )}
          <div className="mt-2"><ErrorNote error={upload.error ?? sample.error} /></div>
        </Card>
      )}
      {amendments.isLoading ? <Spinner /> : !selected ? (
        <Card><Empty title="No amendments to this tender">{tender.is_owner ? "Upload a corrigendum or revised document to version the tender and re-check affected bids." : tender.public_source ? "Corrigenda for this notice are published on the source portal." : "Approved amendments from the procuring authority appear here."}</Empty></Card>
      ) : (
        <Card>
          {rows.length > 1 && (
            <div className="mb-3 flex flex-wrap gap-1.5">
              {rows.map((a) => <Button key={a.id} size="sm" variant={a.id === selected.id ? "primary" : "secondary"} onClick={() => setSelectedId(a.id)}>{a.title}</Button>)}
            </div>
          )}
          <AmendmentDetail key={selected.id} amendment={selected} tender={tender} onStarted={onStarted} onDone={refreshAll}
            workflowId={running?.amendmentId === selected.id ? running.workflowId : null} />
        </Card>
      )}
    </div>
  );
}
