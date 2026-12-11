import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Download, Lock, LockOpen, Play, Trophy } from "lucide-react";
import { useState } from "react";
import { Bar, BarChart, CartesianGrid, ReferenceLine, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";

import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { Kpi, KpiStrip, PALETTE } from "@/components/bi";
import { EvidenceRefs } from "@/components/PageViewer";
import { TenderHeader } from "@/components/TenderHeader";
import { Badge, Banner, Button, Card, Empty, ErrorNote, KeyValues, Modal, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { WorkflowLive } from "@/components/WorkflowLive";
import { useLaunch, useSelectedTender } from "@/hooks/useTender";
import { dateTime, money, titleCase } from "@/lib/format";
import { PriceTable } from "@/pages/BidStudio";
import { FindingCard } from "@/pages/Workbench";
import type { Assessment, Criterion, EvalBid, Evaluation, Evidence, Mapping, PriceCheck, Requirement } from "@/types";

interface BidList {
  tender_status: string; bids_opened_at: string | null; deadline: string | null;
  sealed: { label: string; submitted_at: string | null }[];
  opened: { id: string; supplier_name: string; status: string; submitted_at: string | null; opened_at: string | null }[];
}
interface BidView { bid: { id: string; supplier_name: string }; price_check: PriceCheck; evidence: Evidence[]; mappings: Mapping[]; requirements: Requirement[] }

const short = (name: string) => name.replace(/\s*\((SMC-)?Pvt\)\s*Ltd/i, "");
const EVAL_LABEL: Record<string, string> = { in_review: "In evaluator review", scores_approved: "Scores approved, awaiting report approval", approved: "Report approved", rejected: "Report rejected", stale: "Stale after amendment" };

function OpenBids({ tenderId, list, onDone }: { tenderId: string; list: BidList; onDone: () => void }) {
  const [asking, setAsking] = useState(false);
  const [note, setNote] = useState("");
  const early = !!list.deadline && new Date(list.deadline) > new Date();
  const open = useMutation({
    mutationFn: () => api.post(`/tenders/${tenderId}/open-bids`, { note: note || null }),
    onSuccess: () => { setAsking(false); onDone(); },
  });
  return (
    <>
      <Button variant="primary" icon={<LockOpen className="h-4 w-4" />} disabled={!list.sealed.length || early}
        title={early ? `Bids stay sealed until the deadline, ${dateTime(list.deadline)}` : ""} onClick={() => setAsking(true)}>Open bids</Button>
      {asking && (
        <Modal title="Open sealed bids" onClose={() => setAsking(false)}>
          <p>Opening is a controlled, recorded step. After it, authorised evaluators can read the {list.sealed.length} bid package{list.sealed.length === 1 ? "" : "s"}. It cannot be undone.</p>
          <label className="mt-3 block"><span className="label">Note for the audit trail</span><input className="input mt-1" placeholder="For example: opening committee present" value={note} onChange={(e) => setNote(e.target.value)} /></label>
          <div className="mt-3"><ErrorNote error={open.error} /></div>
          <div className="mt-4 flex justify-end gap-2"><Button onClick={() => setAsking(false)}>Cancel</Button><Button variant="primary" loading={open.isPending} onClick={() => open.mutate()}>Open bids</Button></div>
        </Modal>
      )}
    </>
  );
}

function ScoreCell({ assessment, criterion, onOpen }: { assessment?: Assessment; criterion: Criterion; onOpen: () => void }) {
  if (!assessment) return <td className="td text-center text-ink-faint">-</td>;
  const score = assessment.approved_score ?? assessment.proposed_score;
  const ratio = score == null ? null : score / criterion.weight;
  return (
    <td className="td p-1">
      <button type="button" onClick={onOpen} className={clsx("w-full rounded px-2 py-1.5 text-left ring-1 ring-inset hover:ring-brand-500",
        ratio == null ? "bg-amber-50 ring-amber-200" : ratio >= 0.99 ? "bg-emerald-50 ring-emerald-200" : ratio > 0 ? "bg-white ring-line" : "bg-rose-50 ring-rose-200")}>
        <div className="font-semibold tabular-nums">{score == null ? "Needs evaluator" : `${score} / ${criterion.weight}`}</div>
        <div className="truncate text-[11px] text-ink-soft">{assessment.status === "overridden" ? "Changed by evaluator" : assessment.band_label ?? titleCase(assessment.status)}</div>
      </button>
    </td>
  );
}

function AssessmentDialog({ evaluation, assessment, criterion, bid, editable, onClose }: {
  evaluation: Evaluation; assessment: Assessment; criterion: Criterion; bid: EvalBid; editable: boolean; onClose: () => void;
}) {
  const queryClient = useQueryClient();
  const [score, setScore] = useState(String(assessment.approved_score ?? assessment.proposed_score ?? ""));
  const [note, setNote] = useState("");
  const save = useMutation({
    mutationFn: () => api.patch(`/evaluations/${evaluation.id}/assessments/${assessment.id}`, { score: Number(score), note }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["evaluation"] }); onClose(); },
  });
  return (
    <Modal title={`${criterion.crit_key} ${criterion.name} · ${short(bid.supplier_name)}`} onClose={onClose}>
      <div className="space-y-3">
        <div className="flex flex-wrap items-center gap-2">
          <Badge tone="blue">Computed: {assessment.proposed_score ?? "none"} / {criterion.weight}</Badge>
          {assessment.approved_score != null && assessment.approved_score !== assessment.proposed_score && <Badge tone="amber">Evaluator score: {assessment.approved_score}</Badge>}
          {assessment.band_label && <Badge>{assessment.band_label}</Badge>}
        </div>
        <p>{assessment.rationale}</p>
        {assessment.uncertainty && <Banner tone="amber">{assessment.uncertainty}</Banner>}
        <div><div className="label mb-1">Facts counted from the opened bid</div><KeyValues data={assessment.fact_value} /></div>
        <div><div className="label mb-1">Evidence</div><EvidenceRefs refs={assessment.evidence_refs} /></div>
        {assessment.evaluator_note && <p className="text-[13px] text-ink-soft"><span className="font-medium text-ink">Evaluator note:</span> {assessment.evaluator_note}</p>}
        {editable && (
          <div className="rounded-md border border-line p-3">
            <div className="label mb-1.5">Evaluator score</div>
            <div className="flex flex-wrap gap-2">
              <input className="input w-24" type="number" min={0} max={criterion.weight} step="0.5" aria-label="Score" value={score} onChange={(e) => setScore(e.target.value)} />
              <input className="input min-w-[200px] flex-1" placeholder="Justification (required, kept in the audit trail)" aria-label="Justification" value={note} onChange={(e) => setNote(e.target.value)} />
              <Button variant="primary" disabled={note.trim().length < 3 || score === ""} loading={save.isPending} onClick={() => save.mutate()}>Record score</Button>
            </div>
            <p className="mt-1.5 text-xs text-ink-faint">The computed score is kept alongside the evaluator's score. The rubric itself cannot be changed here.</p>
            <div className="mt-2"><ErrorNote error={save.error} /></div>
          </div>
        )}
      </div>
    </Modal>
  );
}

function GatePanel({ evaluation, bid, editable }: { evaluation: Evaluation; bid: EvalBid; editable: boolean }) {
  const queryClient = useQueryClient();
  const [note, setNote] = useState("");
  const decide = useMutation({
    mutationFn: (decision: string) => api.post(`/evaluations/${evaluation.id}/gate-decision`, { bid_id: bid.bid_id, decision, note }),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["evaluation"] }),
  });
  const pending = bid.gate_result === "pending_human_verification";
  return (
    <div className="rounded-md border border-line p-3">
      <div className="flex flex-wrap items-center gap-2">
        <span className="label">Mandatory eligibility gate</span><StatusBadge status={bid.gate_result} />
        {bid.gate_decision && <span className="text-xs text-ink-soft">decided by {bid.gate_decision.by_name}: {bid.gate_decision.note}</span>}
        {bid.computed_gate !== bid.gate_result && <span className="text-xs text-ink-faint">Rule result was {titleCase(bid.computed_gate).toLowerCase()}</span>}
      </div>
      {bid.gate_detail.failed.length > 0 && <p className="mt-1.5 text-[13px]"><span className="font-medium text-rose-700">Explicitly failed:</span> {bid.gate_detail.failed.join(", ")}</p>}
      {bid.gate_detail.pending.length > 0 && <p className="mt-1 text-[13px]"><span className="font-medium text-amber-700">Missing or unclear evidence:</span> {bid.gate_detail.pending.join(", ")}</p>}
      {pending && <p className="mt-1 text-xs text-ink-faint">Missing or unclear evidence is not treated as failure. A person decides.</p>}
      {editable && pending && (
        <div className="mt-2 flex flex-wrap gap-2">
          <input className="input min-w-[200px] flex-1" placeholder="Justification (required)" aria-label="Gate decision justification" value={note} onChange={(e) => setNote(e.target.value)} />
          <Button disabled={note.trim().length < 3} loading={decide.isPending} onClick={() => decide.mutate("passes_mandatory_gate")}>Confirm pass</Button>
          <Button disabled={note.trim().length < 3} loading={decide.isPending} onClick={() => decide.mutate("fails_mandatory_gate")}>Confirm fail</Button>
        </div>
      )}
      <div className="mt-2"><ErrorNote error={decide.error} /></div>
    </div>
  );
}

function BidDetail({ evaluation, bid, editable }: { evaluation: Evaluation; bid: EvalBid; editable: boolean }) {
  const view = useQuery({ queryKey: ["bid-assessment", bid.bid_id], queryFn: () => api.get<BidView>(`/bids/${bid.bid_id}/assessment`) });
  const gaps = (view.data?.mappings ?? []).filter((m) => m.status !== "compliant" && m.status !== "not_applicable");
  return (
    <Card title={short(bid.supplier_name)}>
      <div className="space-y-3">
        <GatePanel evaluation={evaluation} bid={bid} editable={editable} />
        {view.isLoading ? <Spinner /> : view.data ? (
          <>
            <div className="rounded-md border border-line"><div className="border-b border-line bg-slate-50 px-3 py-1.5 font-medium">Financial calculation</div><PriceTable check={view.data.price_check} /></div>
            <div className="rounded-md border border-line">
              <div className="border-b border-line bg-slate-50 px-3 py-1.5 font-medium">Requirements not fully evidenced · {gaps.length}</div>
              {gaps.length ? (
                <ul className="divide-y divide-line">
                  {gaps.map((m) => (
                    <li key={m.id} className="px-3 py-2">
                      <div className="flex flex-wrap items-center gap-2"><span className="font-mono text-xs font-semibold">{m.req_key}</span><StatusBadge status={m.status} /><EvidenceRefs refs={m.evidence_refs} /></div>
                      <p className="mt-1 text-[13px] text-ink-soft">{m.rationale}</p>
                    </li>
                  ))}
                </ul>
              ) : <p className="p-3 text-ink-soft">Every assessed requirement is evidenced.</p>}
            </div>
            <p className="text-xs text-ink-faint">{view.data.evidence.length} evidence documents were lodged with this bid. Viewing an opened bid is recorded in the audit trail.</p>
          </>
        ) : <ErrorNote error={view.error} />}
      </div>
    </Card>
  );
}

function EvaluationView({ evaluation }: { evaluation: Evaluation }) {
  const { can } = useSession();
  const queryClient = useQueryClient();
  const results = evaluation.results;
  const [selected, setSelected] = useState<string>(results.bids[0]?.bid_id ?? "");
  const [cell, setCell] = useState<{ assessment: Assessment; criterion: Criterion; bid: EvalBid } | null>(null);
  const [note, setNote] = useState("");
  const refresh = () => { for (const key of ["evaluation", "tender", "tenders", "tender-bids", "overview"]) queryClient.invalidateQueries({ queryKey: [key] }); };
  const approveScores = useMutation({ mutationFn: () => api.post(`/evaluations/${evaluation.id}/approve-scores`), onSuccess: refresh });
  const decideReport = useMutation({ mutationFn: (decision: string) => api.post(`/evaluations/${evaluation.id}/approve`, { decision, note: note || null }), onSuccess: refresh });
  const report = useMutation({ mutationFn: () => api.download("GET", `/evaluations/${evaluation.id}/report`, "evaluation-report.docx") });

  const editable = evaluation.status === "in_review" && can("bids:evaluate");
  const byCell = new Map(evaluation.assessments.map((a) => [`${a.bid_id}:${a.criterion_id}`, a]));
  const selectedBid = results.bids.find((b) => b.bid_id === selected);
  const chart = results.bids.map((b) => ({ name: short(b.supplier_name), technical: b.technical_total, price: b.evaluated_total }));

  return (
    <div className="space-y-4">
      <KpiStrip>
        <Kpi color={PALETTE[0]} label="Bids opened" value={results.bids.length} sub={`Rubric v${results.rubric_version} · ${results.selection_method}`} />
        <Kpi color={PALETTE[2]} label="Qualified" value={results.bids.filter((b) => b.qualified).length} sub={results.pass_mark != null ? `Pass mark ${results.pass_mark}` : undefined} />
        <Kpi color={PALETTE[3]} label="Gates awaiting a person" value={results.bids.filter((b) => b.gate_result === "pending_human_verification").length} />
        <Kpi color={PALETTE[7]} label="Non-responsive" value={results.bids.filter((b) => b.non_responsive).length} />
        <Kpi color={PALETTE[6]} label="Lowest evaluated price" value={results.bids.length ? money(Math.min(...results.bids.map((b) => b.evaluated_total))).replace("PKR ", "") : "-"} sub="PKR, after arithmetic correction" />
        <Kpi color={PALETTE[1]} label="Open findings" value={evaluation.findings.length} sub={`${results.bids.reduce((sum, b) => sum + b.price_corrections.length, 0)} price corrections`} />
      </KpiStrip>
      {evaluation.stale_reason && <Banner tone="amber">{evaluation.stale_reason} The result below is preserved as recorded under tender version {evaluation.tender_version_number}; run the evaluation again for version {evaluation.current_tender_version}.</Banner>}

      <Card flush title={<span className="flex items-center gap-2">Bid comparison<StatusBadge status={evaluation.status === "in_review" ? "waiting_human" : evaluation.status} label={EVAL_LABEL[evaluation.status]} /></span>}
        action={<><span className="text-xs text-ink-faint">Rubric v{results.rubric_version} · {results.selection_method} · tender v{evaluation.tender_version_number}</span>
          <Button size="sm" icon={<Download className="h-3.5 w-3.5" />} loading={report.isPending} onClick={() => report.mutate()}>Evaluation report (DOCX)</Button></>}>
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-line bg-slate-50"><tr>
              <th className="th">Rank</th><th className="th">Bidder</th><th className="th">Eligibility gate</th><th className="th text-right">Technical marks</th>
              <th className="th text-right">Quoted total</th><th className="th text-right">Evaluated total</th><th className="th">Findings</th><th className="th">Outcome</th>
            </tr></thead>
            <tbody className="divide-y divide-line">
              {results.bids.map((b) => (
                <tr key={b.bid_id} onClick={() => setSelected(b.bid_id)} className={clsx("cursor-pointer hover:bg-slate-50", selected === b.bid_id && "bg-brand-50")}>
                  <td className="td font-semibold tabular-nums">{b.rank ?? "-"}</td>
                  <td className="td font-medium">{short(b.supplier_name)}</td>
                  <td className="td"><StatusBadge status={b.gate_result} /></td>
                  <td className="td text-right tabular-nums">{b.technical_total} / {results.technical_total}{!b.complete && <div className="text-[11px] text-amber-700">Incomplete</div>}</td>
                  <td className="td text-right tabular-nums">{money(b.quoted_total)}</td>
                  <td className="td text-right tabular-nums">{money(b.evaluated_total)}{b.price_corrections.length > 0 && <div className="text-[11px] text-rose-700">{b.price_corrections.length} arithmetic correction{b.price_corrections.length === 1 ? "" : "s"}</div>}</td>
                  <td className="td tabular-nums">{b.open_findings || "-"}</td>
                  <td className="td"><StatusBadge status={b.qualified ? "passed" : b.non_responsive ? "failed" : "pending"} label={b.qualified ? "Qualified" : b.non_responsive ? "Non-responsive" : "Not qualified"} />
                    {b.reasons.length > 0 && <div className="mt-0.5 max-w-xs text-[11px] text-ink-soft">{b.reasons.join("; ")}</div>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <div className="grid gap-4 border-t border-line p-4 lg:grid-cols-2">
          <div>
            <div className="label mb-1">Technical marks{results.pass_mark != null && ` (pass mark ${results.pass_mark})`}</div>
            <div className="h-40"><ResponsiveContainer><BarChart data={chart} margin={{ left: -10, right: 10, top: 5 }}>
              <CartesianGrid vertical={false} stroke="#e3e8ef" /><XAxis dataKey="name" tick={{ fontSize: 11 }} /><YAxis domain={[0, results.technical_total]} tick={{ fontSize: 11 }} />
              <Tooltip />{results.pass_mark != null && <ReferenceLine y={results.pass_mark} stroke="#d97706" strokeDasharray="4 3" />}
              <Bar dataKey="technical" name="Technical marks" fill="#2456c8" radius={[3, 3, 0, 0]} barSize={36} />
            </BarChart></ResponsiveContainer></div>
          </div>
          <div className="rounded-md border border-line bg-slate-50 p-3">
            <div className="flex items-center gap-2 font-semibold"><Trophy className="h-4 w-4 text-brand-600" />Computed ranking, for human decision</div>
            {results.recommendation
              ? <p className="mt-1"><span className="font-medium">{short(results.recommendation.supplier_name)}</span> ranks first. {results.recommendation.basis}</p>
              : <p className="mt-1 text-ink-soft">No bid currently qualifies. Resolve pending eligibility decisions and unscored criteria first.</p>}
            <p className="mt-2 text-xs text-ink-soft">{results.disclaimer}</p>
          </div>
        </div>
      </Card>

      <Card flush title="Criterion-by-criterion scoring" action={<span className="text-xs text-ink-faint">Select a cell for rationale, evidence{editable && " and evaluator override"}</span>}>
        <div className="overflow-x-auto">
          <table className="w-full">
            <thead className="border-b border-line bg-slate-50"><tr><th className="th">Criterion</th>{results.bids.map((b) => <th key={b.bid_id} className="th min-w-[150px]">{short(b.supplier_name)}</th>)}</tr></thead>
            <tbody className="divide-y divide-line">
              {evaluation.criteria.map((c) => (
                <tr key={c.id}>
                  <td className="td"><div className="font-medium"><span className="mr-1.5 font-mono text-xs text-ink-faint">{c.crit_key}</span>{c.name}</div><div className="text-xs text-ink-faint">Max {c.weight}{c.mandatory_gate && " · zero is non-responsive"}</div></td>
                  {results.bids.map((b) => {
                    const a = byCell.get(`${b.bid_id}:${c.id}`);
                    return <ScoreCell key={b.bid_id} assessment={a} criterion={c} onOpen={() => a && setCell({ assessment: a, criterion: c, bid: b })} />;
                  })}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
        <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">Every bid is scored against the same approved rubric version. Bands are applied by code to facts counted from each bid's lodged evidence.</p>
      </Card>

      {selectedBid && <BidDetail key={selectedBid.bid_id} evaluation={evaluation} bid={selectedBid} editable={editable} />}

      <Card title={`Red Team / Integrity findings · ${evaluation.findings.length}`}>
        {evaluation.findings.length ? <ul className="space-y-2">{evaluation.findings.map((f) => <FindingCard key={f.id} finding={f} />)}</ul> : <Empty title="No findings on this evaluation" />}
      </Card>

      <Card title="Human approval">
        <ol className="space-y-3">
          <li className="flex flex-wrap items-center justify-between gap-2">
            <div><div className="font-medium">1. Evaluator approves the scores</div><div className="text-xs text-ink-faint">Requires every criterion scored and every pending eligibility gate decided.</div></div>
            {evaluation.status === "in_review" ? <Button variant="primary" disabled={!can("scores:approve")} title={can("scores:approve") ? "" : "Requires the evaluator role"} loading={approveScores.isPending} onClick={() => approveScores.mutate()}>Approve scores</Button> : <StatusBadge status={evaluation.status === "stale" ? "stale" : "approved"} label={evaluation.status === "stale" ? "Stale" : "Scores approved"} />}
          </li>
          <li className="flex flex-wrap items-center justify-between gap-2 border-t border-line pt-3">
            <div><div className="font-medium">2. Approver decides on the evaluation report</div><div className="text-xs text-ink-faint">This records a decision on the report. It is not a contract award.</div></div>
            {evaluation.status === "scores_approved" ? (
              <div className="flex flex-wrap gap-2">
                <input className="input w-64" placeholder="Decision note" aria-label="Decision note" value={note} onChange={(e) => setNote(e.target.value)} />
                <Button variant="primary" disabled={!can("evaluation:approve")} title={can("evaluation:approve") ? "" : "Requires the approver role"} loading={decideReport.isPending} onClick={() => decideReport.mutate("approved")}>Approve report</Button>
                <Button disabled={!can("evaluation:approve")} loading={decideReport.isPending} onClick={() => decideReport.mutate("rejected")}>Reject</Button>
              </div>
            ) : ["approved", "rejected"].includes(evaluation.status) ? <span className="flex items-center gap-2"><StatusBadge status={evaluation.status} label={`Report ${evaluation.status}`} />{evaluation.decision_note && <span className="text-xs text-ink-soft">{evaluation.decision_note}</span>}</span> : <span className="text-xs text-ink-faint">Waiting for step 1</span>}
          </li>
        </ol>
        <div className="mt-3"><ErrorNote error={approveScores.error ?? decideReport.error ?? report.error} /></div>
        {evaluation.history.length > 1 && (
          <div className="mt-4 border-t border-line pt-3"><div className="label mb-1">Evaluation history (earlier results are preserved)</div>
            <ul className="text-xs text-ink-soft">{evaluation.history.map((h) => <li key={h.id}>{dateTime(h.created_at)} · tender v{h.tender_version_number} · {EVAL_LABEL[h.status] ?? h.status}{h.is_current && " · current"}</li>)}</ul></div>
        )}
      </Card>

      {cell && <AssessmentDialog evaluation={evaluation} {...cell} editable={editable} onClose={() => setCell(null)} />}
    </div>
  );
}

export default function EvaluationRoom() {
  const { can, isAuthority } = useSession();
  const queryClient = useQueryClient();
  const { tender, tenders, select, isLoading, error, empty } = useSelectedTender("/app/evaluation");
  const tenderId = tender?.id;
  const owner = !!tender?.is_owner;
  const list = useQuery({ queryKey: ["tender-bids", tenderId], queryFn: () => api.get<BidList>(`/tenders/${tenderId}/bids`), enabled: owner });
  const evaluation = useQuery({ queryKey: ["evaluation", tenderId], queryFn: () => api.get<Evaluation | null>(`/tenders/${tenderId}/evaluation`), enabled: owner });
  const run = useLaunch([["evaluation"], ["tender-bids"], ["tender"], ["tenders"]]);
  const refresh = () => { for (const key of ["tender-bids", "tender", "tenders", "overview"]) queryClient.invalidateQueries({ queryKey: [key] }); };

  if (!isAuthority) return <><PageHeader title="Authority Evaluation Room" /><Card><Empty title="This room belongs to the procuring authority">Suppliers cannot see other bids, evaluation notes or scores. </Empty></Card></>;
  if (empty) return <Card><Empty title="No tenders yet" /></Card>;
  if (isLoading || !tender) return error ? <ErrorNote error={error} /> : <Spinner />;
  const bids = list.data;
  const opened = !!bids?.opened.length;
  const current = evaluation.data;
  const needsRun = opened && (!current || current.status === "stale" || current.tender_version_number !== tender.current_version);

  return (
    <>
      <TenderHeader tender={tender} tenders={tenders} onSelect={select} actions={<>
        {bids && !opened && can("bids:open") && <OpenBids tenderId={tender.id} list={bids} onDone={refresh} />}
        {opened && can("bids:evaluate") && (
          <Button variant={needsRun ? "primary" : "secondary"} icon={<Play className="h-4 w-4" />} loading={run.pending} disabled={tender.rubric_status !== "approved"}
            title={tender.rubric_status !== "approved" ? "The rubric must be approved first" : ""} onClick={() => run.start(`/tenders/${tender.id}/evaluate`)}>
            {current ? "Run evaluation again" : "Run evaluation"}
          </Button>
        )}
        <span className="ml-auto text-xs text-ink-soft">
          {bids?.bids_opened_at ? `Bids opened ${dateTime(bids.bids_opened_at)}` : `${bids?.sealed.length ?? 0} sealed bid${bids?.sealed.length === 1 ? "" : "s"} received`}
          {tender.rubric_status && ` · rubric ${tender.rubric_status}`}
        </span>
      </>} />
      <div className="space-y-3">
        <ErrorNote error={run.error ?? list.error ?? evaluation.error} />
        <WorkflowLive workflowId={run.workflowId} onDone={run.refresh} />
        {opened && tender.rubric_status !== "approved" && <Banner tone="amber">The rubric for version {tender.current_version} needs approval before bids can be evaluated against it. Approve it in the Tender Workbench.</Banner>}
        {list.isLoading || evaluation.isLoading ? <Spinner /> : !bids ? null : !opened ? (
          <Card title="Sealed bids">
            {bids.sealed.length ? (
              <>
                <ul className="grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
                  {bids.sealed.map((b) => (
                    <li key={b.label} className="flex items-center gap-3 rounded-md border border-line bg-slate-50 px-3 py-2.5">
                      <Lock className="h-5 w-5 text-ink-faint" />
                      <div><div className="font-medium">{b.label}</div><div className="text-xs text-ink-faint">Lodged {dateTime(b.submitted_at)}</div></div>
                    </li>
                  ))}
                </ul>
                <p className="mt-3 text-xs text-ink-faint">Before opening, the API gives the authority only the number of packages and when they were lodged. Bidder names, documents and prices are withheld on the server, not just hidden here.</p>
              </>
            ) : <Empty title="No bids have been lodged for this tender" />}
          </Card>
        ) : current ? <EvaluationView key={current.id} evaluation={current} /> : (
          <Card title="Opened bids">
            <ul className="divide-y divide-line">{bids.opened.map((b) => <li key={b.id} className="flex items-center justify-between py-2"><span className="font-medium">{short(b.supplier_name)}</span><span className="text-xs text-ink-faint">Opened {dateTime(b.opened_at)}</span></li>)}</ul>
            <p className="mt-3 text-ink-soft">Run the evaluation to check eligibility gates, score each bid against the approved rubric and have the Red Team agent challenge the result.</p>
          </Card>
        )}
      </div>
    </>
  );
}
