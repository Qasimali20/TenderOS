import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Check, Download, FileCheck2, Lock, PenLine, Play, Upload, X } from "lucide-react";
import { useState, type FormEvent } from "react";
import { Link } from "react-router-dom";

import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { TransitionRow } from "@/components/AmendmentPanel";
import { EvidenceRefs } from "@/components/PageViewer";
import { Dial, Kpi, KpiStrip, PALETTE, StackBar, statusItems, Tile } from "@/components/bi";
import { TenderHeader } from "@/components/TenderHeader";
import { Badge, Banner, Button, Card, Empty, ErrorNote, InferenceTag, PageHeader, Spinner, StatusBadge, Tabs } from "@/components/ui";
import { WorkflowLive } from "@/components/WorkflowLive";
import { useLaunch, useSelectedTender } from "@/hooks/useTender";
import { dateTime, money, titleCase } from "@/lib/format";
import { FindingCard } from "@/pages/Workbench";
import type { Bid, BidSummary, Compliance, Evidence, Mapping, PriceCheck, Requirement } from "@/types";

type Tab = "matrix" | "evidence" | "draft" | "price" | "findings";
const GAP = new Set(["missing", "expired", "conflicting", "partially_compliant", "requires_verification"]);
const EVIDENCE_TYPES = [
  "ntn_certificate", "gst_certificate", "active_taxpayer_status", "cnic", "company_registration", "non_blacklisting_undertaking",
  "warranty_certificate", "manufacturer_authorization", "oem_datasheet", "completed_contract", "current_contracts_statement",
  "litigation_declaration", "audited_financials", "staff_list", "office_proof", "bid_security", "quality_certificate", "bid_form", "other",
];
const SUPPORT_LABEL: Record<string, string> = { yes: "Supported by cited evidence", partly: "Partly supported", no: "Not supported", unchecked: "Not checked", edited: "Edited by a person" };

function Matrix({ requirements, mappings }: { requirements: Requirement[]; mappings: Mapping[] }) {
  const [filter, setFilter] = useState<"all" | "gaps" | "mandatory">("all");
  const [open, setOpen] = useState<string | null>(null);
  const byKey = new Map(mappings.map((m) => [m.req_key, m]));
  const rows = requirements.filter((r) => r.change_type !== "removed").filter((r) => {
    const status = byKey.get(r.req_key)?.status;
    return filter === "all" || (filter === "mandatory" ? r.mandatory : !!status && GAP.has(status));
  });
  return (
    <Card flush title="Compliance matrix" action={
      <div className="flex gap-1">{(["all", "gaps", "mandatory"] as const).map((f) => <Button key={f} size="sm" variant={filter === f ? "primary" : "ghost"} onClick={() => setFilter(f)}>{f === "all" ? "All" : f === "gaps" ? "Gaps only" : "Mandatory"}</Button>)}</div>}>
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="border-b border-line bg-slate-50"><tr><th className="th w-20">Ref</th><th className="th">Requirement</th><th className="th w-44">Status</th><th className="th">Evidence</th><th className="th">Next action</th></tr></thead>
          <tbody className="divide-y divide-line">
            {rows.map((r) => {
              const m = byKey.get(r.req_key);
              return [
                <tr key={r.id} className="cursor-pointer hover:bg-slate-50" onClick={() => setOpen(open === r.id ? null : r.id)}>
                  <td className="td whitespace-nowrap font-mono text-xs font-semibold">{r.req_key}</td>
                  <td className="td"><div>{r.description}</div><div className="mt-0.5 flex gap-1">{r.mandatory && <Badge tone="blue">Mandatory</Badge>}<Badge>{titleCase(r.requirement_type)}</Badge></div></td>
                  <td className="td">{m ? <><StatusBadge status={m.status} />{m.review_required && <div className="mt-1 text-[11px] text-amber-700">Needs human verification</div>}</> : <span className="text-xs text-ink-faint">Not assessed</span>}</td>
                  <td className="td" onClick={(e) => e.stopPropagation()}>{m ? <EvidenceRefs refs={m.evidence_refs} /> : null}</td>
                  <td className="td text-[13px] text-ink-soft">{m?.next_action}</td>
                </tr>,
                open === r.id && m && (
                  <tr key={`${r.id}-detail`} className="bg-slate-50"><td /><td colSpan={4} className="px-3 py-3">
                    <p>{m.rationale}</p>
                    {m.checks.length > 0 && (
                      <ul className="mt-2 space-y-1 text-[13px]">
                        {m.checks.map((c, i) => (
                          <li key={i} className="flex items-start gap-1.5">
                            {c.passed ? <Check className="mt-0.5 h-3.5 w-3.5 shrink-0 text-emerald-600" /> : <X className="mt-0.5 h-3.5 w-3.5 shrink-0 text-rose-600" />}
                            <span><span className="font-medium">{titleCase(c.name)}:</span> {c.detail}</span>
                          </li>
                        ))}
                      </ul>
                    )}
                    {m.missing_information.length > 0 && <p className="mt-2 text-[13px] text-ink-soft"><span className="font-medium text-ink">Missing:</span> {m.missing_information.join("; ")}</p>}
                    <div className="mt-2 flex items-center gap-2 text-xs text-ink-faint">Status decided by rules in code. Document reading: <InferenceTag mode={m.inference_mode} /> · tender version {m.tender_version_number}</div>
                  </td></tr>
                ),
              ];
            })}
          </tbody>
        </table>
      </div>
      {!rows.length && <Empty title="Nothing matches this filter" />}
    </Card>
  );
}

export function EvidenceLibrary({ evidence }: { evidence: Evidence[] }) {
  const { can } = useSession();
  const queryClient = useQueryClient();
  const [adding, setAdding] = useState(false);
  const upload = useMutation({
    mutationFn: (form: FormData) => api.upload("/supplier/evidence", form),
    onSuccess: () => { setAdding(false); for (const key of ["compliance", "evidence", "overview"]) queryClient.invalidateQueries({ queryKey: [key] }); },
  });
  const submit = (e: FormEvent<HTMLFormElement>) => {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    for (const key of ["issuer", "issued_to", "issue_date", "expiry_date"]) if (!form.get(key)) form.delete(key);
    upload.mutate(form);
  };
  const today = new Date().toISOString().slice(0, 10);
  return (
    <Card flush title={`Evidence library · ${evidence.length} documents`} action={can("supplier:evidence") && <Button size="sm" icon={<Upload className="h-3.5 w-3.5" />} onClick={() => setAdding((v) => !v)}>Add evidence</Button>}>
      {adding && (
        <form onSubmit={submit} className="grid gap-2 border-b border-line bg-slate-50 p-4 md:grid-cols-3">
          <input className="input md:col-span-2" name="title" required maxLength={300} placeholder="Title, e.g. ISO 9001 certificate" aria-label="Title" />
          <select className="input" name="evidence_type" required aria-label="Evidence type">{EVIDENCE_TYPES.map((t) => <option key={t} value={t}>{titleCase(t)}</option>)}</select>
          <input className="input" name="issuer" placeholder="Issuer" aria-label="Issuer" />
          <input className="input" name="issued_to" placeholder="Issued to (legal entity)" aria-label="Issued to" />
          <div className="flex gap-2">
            <input className="input" type="date" name="issue_date" title="Issue date" aria-label="Issue date" />
            <input className="input" type="date" name="expiry_date" title="Expiry date" aria-label="Expiry date" />
          </div>
          <input className="md:col-span-2" type="file" name="file" required accept=".pdf,.docx,.xlsx,.png,.jpg,.jpeg" aria-label="File" />
          <div className="flex justify-end gap-2"><Button onClick={() => setAdding(false)}>Cancel</Button><Button type="submit" variant="primary" loading={upload.isPending}>Upload</Button></div>
          <p className="text-xs text-ink-faint md:col-span-3">You enter the facts from the document. The platform never fills in a certificate, date or figure for you. Re-run the assessment after adding evidence.</p>
          <div className="md:col-span-3"><ErrorNote error={upload.error} /></div>
        </form>
      )}
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="border-b border-line bg-slate-50"><tr><th className="th">Document</th><th className="th">Type</th><th className="th">Issuer</th><th className="th">Issued to</th><th className="th">Issued</th><th className="th">Expires</th><th className="th">Verification</th></tr></thead>
          <tbody className="divide-y divide-line">
            {evidence.map((e) => {
              const expired = !!e.expiry_date && e.expiry_date < today;
              return (
                <tr key={e.id}>
                  <td className="td"><EvidenceRefs refs={[{ document_id: e.document_id, page: e.page, title: e.title }]} /></td>
                  <td className="td text-xs">{titleCase(e.evidence_type)}</td>
                  <td className="td text-[13px]">{e.issuer ?? "-"}</td><td className="td text-[13px]">{e.issued_to ?? "-"}</td>
                  <td className="td whitespace-nowrap text-xs">{dateTime(e.issue_date, false)}</td>
                  <td className={clsx("td whitespace-nowrap text-xs", expired && "font-semibold text-rose-700")}>{dateTime(e.expiry_date, false)}{expired && " (expired)"}</td>
                  <td className="td"><StatusBadge status={e.verification_status} /></td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>
      {!evidence.length && <Empty title="No evidence uploaded yet" />}
    </Card>
  );
}

function Draft({ bid, evidence }: { bid: Bid; evidence: Evidence[] }) {
  const queryClient = useQueryClient();
  const [editing, setEditing] = useState<{ key: string; index: number; text: string } | null>(null);
  const titles = new Map(evidence.map((e) => [e.id, e]));
  const save = useMutation({
    mutationFn: () => api.patch(`/supplier/bids/${bid.id}/draft`, { section_key: editing!.key, index: editing!.index, text: editing!.text }),
    onSuccess: () => { setEditing(null); queryClient.invalidateQueries({ queryKey: ["bid", bid.id] }); },
  });
  if (!bid.draft_sections.length) return <Card><Empty title="No draft response yet">Prepare the bid draft. The agent writes only from your evidence library and marks anything it cannot support.</Empty></Card>;
  return (
    <div className="space-y-3">
      {bid.status === "draft" && <Banner tone="amber">Draft prepared with AI assistance. It is not approved for submission until an authorised person reviews and approves it.</Banner>}
      {bid.questions.length > 0 && (
        <Card title="Questions for you"><ul className="list-disc space-y-1 pl-5">{bid.questions.map((q) => <li key={q}>{q}</li>)}</ul>
          <p className="mt-2 text-xs text-ink-faint">Where information was missing, the agent asked instead of inventing an answer.</p></Card>
      )}
      {bid.draft_sections.map((section) => (
        <Card key={section.key} title={section.title}>
          <ul className="space-y-3">
            {section.paragraphs.map((p, index) => {
              const isEditing = editing?.key === section.key && editing.index === index;
              return (
                <li key={index} className={clsx("border-l-2 pl-3", p.support === "no" ? "border-rose-400" : p.support === "partly" ? "border-amber-400" : "border-emerald-400")}>
                  {isEditing ? (
                    <div>
                      <textarea className="input h-24 py-2" aria-label="Paragraph text" value={editing.text} onChange={(e) => setEditing({ ...editing, text: e.target.value })} />
                      <div className="mt-1 flex gap-2"><Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Save</Button><Button size="sm" onClick={() => setEditing(null)}>Cancel</Button></div>
                      <div className="mt-1"><ErrorNote error={save.error} /></div>
                    </div>
                  ) : <p>{p.text}</p>}
                  <div className="mt-1 flex flex-wrap items-center gap-1.5 text-xs">
                    <StatusBadge status={p.support} label={SUPPORT_LABEL[p.support] ?? titleCase(p.support)} />
                    <EvidenceRefs refs={p.evidence_ids.map((id) => titles.get(id)).filter((e): e is Evidence => !!e).map((e) => ({ document_id: e.document_id, page: e.page, title: e.title }))} />
                    {bid.status === "draft" && !isEditing && <button type="button" className="inline-flex items-center gap-1 text-brand-600 hover:underline" onClick={() => setEditing({ key: section.key, index, text: p.text })}><PenLine className="h-3 w-3" />Edit</button>}
                  </div>
                  {p.reason && p.support !== "yes" && <p className="mt-1 text-xs text-ink-soft">{p.reason}</p>}
                </li>
              );
            })}
          </ul>
        </Card>
      ))}
    </div>
  );
}

type Line = { item: string; quantity: string; unit_price: string; total_price: string };

/** Prices are typed by the supplier. Nothing here is generated or suggested by a model. */
function PriceEditor({ bid }: { bid: Bid }) {
  const queryClient = useQueryClient();
  const blank: Line = { item: "", quantity: "1", unit_price: "", total_price: "" };
  const [lines, setLines] = useState<Line[]>(bid.price_schedule.length
    ? bid.price_schedule.map((l) => ({ item: l.item, quantity: String(l.quantity), unit_price: String(l.unit_price), total_price: String(l.total_price) }))
    : [blank]);
  const [declared, setDeclared] = useState(bid.declared_total != null ? String(bid.declared_total) : "");
  const update = (index: number, patch: Partial<Line>) => setLines((rows) => rows.map((row, i) => {
    if (i !== index) return row;
    const next = { ...row, ...patch };
    // Keep the line total in step with quantity x unit price until the supplier types a different total.
    const auto = String((Number(row.quantity) || 0) * (Number(row.unit_price) || 0));
    if (!("total_price" in patch) && (row.total_price === "" || row.total_price === auto)) {
      next.total_price = String((Number(next.quantity) || 0) * (Number(next.unit_price) || 0));
    }
    return next;
  }));
  const valid = lines.filter((l) => l.item.trim() && Number(l.quantity) > 0);
  const sum = valid.reduce((total, l) => total + (Number(l.total_price) || 0), 0);
  const save = useMutation({
    mutationFn: () => api.put(`/supplier/bids/${bid.id}/inputs`, {
      price_schedule: valid.map((l) => ({ item: l.item.trim(), quantity: Number(l.quantity), unit_price: Number(l.unit_price) || 0, total_price: Number(l.total_price) || 0 })),
      declared_total: declared === "" ? sum : Number(declared),
    }),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["bid", bid.id] }); queryClient.invalidateQueries({ queryKey: ["my-bids"] }); },
  });
  const cell = "input h-8 text-right tabular-nums";
  return (
    <Card flush title="Your price schedule" action={<>
      {save.isSuccess && <span className="text-xs text-emerald-700">Saved</span>}
      <Button size="sm" onClick={() => setLines((rows) => [...rows, blank])}>Add line</Button>
      <Button size="sm" variant="primary" disabled={!valid.length} loading={save.isPending} onClick={() => save.mutate()}>Save prices</Button>
    </>}>
      <table className="w-full">
        <thead className="border-b border-line bg-slate-50"><tr><th className="th">Item</th><th className="th w-28 text-right">Quantity</th><th className="th w-40 text-right">Unit price (PKR)</th><th className="th w-44 text-right">Line total (PKR)</th><th className="th w-10" /></tr></thead>
        <tbody className="divide-y divide-line">
          {lines.map((line, index) => (
            <tr key={index}>
              <td className="p-1.5"><input className="input h-8" aria-label="Item" placeholder="Item as named in the tender" value={line.item} onChange={(e) => update(index, { item: e.target.value })} /></td>
              <td className="p-1.5"><input className={cell} aria-label="Quantity" type="number" min={0} step="any" value={line.quantity} onChange={(e) => update(index, { quantity: e.target.value })} /></td>
              <td className="p-1.5"><input className={cell} aria-label="Unit price" type="number" min={0} step="any" value={line.unit_price} onChange={(e) => update(index, { unit_price: e.target.value })} /></td>
              <td className="p-1.5"><input className={cell} aria-label="Line total" type="number" min={0} step="any" value={line.total_price} onChange={(e) => update(index, { total_price: e.target.value })} /></td>
              <td className="p-1.5 text-center"><button type="button" aria-label="Remove line" className="rounded p-1 text-ink-faint hover:bg-slate-100" onClick={() => setLines((rows) => rows.length > 1 ? rows.filter((_, i) => i !== index) : [blank])}><X className="h-4 w-4" /></button></td>
            </tr>
          ))}
        </tbody>
        <tfoot className="border-t border-line bg-slate-50">
          <tr><td className="td font-medium" colSpan={3}>Total stated in your bid (leave empty to use the sum of the lines, {money(sum)})</td>
            <td className="p-1.5"><input className={cell} aria-label="Stated bid total" type="number" min={0} step="any" placeholder={String(sum)} value={declared} onChange={(e) => setDeclared(e.target.value)} /></td><td /></tr>
        </tfoot>
      </table>
      <div className="px-3 pb-2"><ErrorNote error={save.error} /></div>
    </Card>
  );
}

export function PriceTable({ check, declared }: { check: PriceCheck; declared?: number | null }) {
  if (!check.rows.length) return <Empty title="No price schedule entered" />;
  return (
    <>
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="border-b border-line bg-slate-50"><tr><th className="th">Item</th><th className="th text-right">Quantity</th><th className="th text-right">Unit price</th><th className="th text-right">Quoted total</th><th className="th text-right">Quantity × unit price</th><th className="th" /></tr></thead>
          <tbody className="divide-y divide-line">
            {check.rows.map((row) => (
              <tr key={row.item} className={row.matches === false ? "bg-rose-50/60" : ""}>
                <td className="td">{row.item}</td><td className="td text-right tabular-nums">{row.quantity}</td>
                <td className="td text-right tabular-nums">{money(row.unit_price)}</td><td className="td text-right tabular-nums">{money(row.total_price)}</td>
                <td className="td text-right tabular-nums">{money(row.computed_total)}</td>
                <td className="td">{row.matches === false ? <Badge tone="red">Arithmetic error</Badge> : <Check className="h-4 w-4 text-emerald-600" />}</td>
              </tr>
            ))}
          </tbody>
          <tfoot className="border-t border-line bg-slate-50 font-semibold">
            <tr><td className="td" colSpan={3}>Quoted bid total</td><td className="td text-right tabular-nums">{money(check.quoted_total ?? declared)}</td><td className="td text-right tabular-nums">{money(check.evaluated_total)}</td><td className="td text-xs font-normal text-ink-faint">Evaluated total</td></tr>
          </tfoot>
        </table>
      </div>
      {check.corrections.length > 0 && (
        <ul className="space-y-1 border-t border-line p-3 text-[13px]">
          {check.corrections.map((c, i) => <li key={i}><span className="font-medium">{c.item}:</span> quoted {money(c.quoted_total)}, corrected to {money(c.corrected_total)} ({c.difference > 0 ? "+" : ""}{money(c.difference)}). Rule: {titleCase(c.rule).toLowerCase()}.</li>)}
        </ul>
      )}
      <p className="border-t border-line px-3 py-2 text-xs text-ink-faint">Totals are recomputed in code. Where a line total disagrees with quantity × unit price, the unit price prevails, as the tender's arithmetic-correction clause states.</p>
    </>
  );
}

export default function BidStudio() {
  const { can, isSupplier } = useSession();
  const queryClient = useQueryClient();
  const { tender, tenders, select, isLoading, error, empty } = useSelectedTender("/app/bid-studio");
  const tenderId = tender?.id;
  const [tab, setTab] = useState<Tab>("matrix");
  const [version, setVersion] = useState<number | null>(null);

  const bids = useQuery({ queryKey: ["my-bids"], queryFn: () => api.get<BidSummary[]>("/supplier/bids"), enabled: isSupplier });
  const bidId = bids.data?.find((b) => b.tender_id === tenderId)?.id;
  const bid = useQuery({ queryKey: ["bid", bidId], queryFn: () => api.get<Bid>(`/supplier/bids/${bidId}`), enabled: !!bidId });
  const compliance = useQuery({
    queryKey: ["compliance", tenderId, version], enabled: !!tenderId && isSupplier,
    queryFn: () => api.get<Compliance>(`/supplier/tenders/${tenderId}/compliance${version ? `?version=${version}` : ""}`),
  });
  const refreshKeys = [["compliance"], ["bid"], ["my-bids"], ["findings"]];
  const assess = useLaunch(refreshKeys);
  const prepare = useLaunch(refreshKeys);
  const refresh = () => refreshKeys.forEach((queryKey) => queryClient.invalidateQueries({ queryKey }));
  const act = useMutation({ mutationFn: (action: "approve" | "reopen" | "lodge") => api.post(`/supplier/bids/${bidId}/${action}`), onSuccess: refresh });
  const exporting = useMutation({ mutationFn: (format: "docx" | "xlsx") => api.download("POST", `/supplier/bids/${bidId}/export?format=${format}`, `bid.${format}`) });

  if (!isSupplier) return <><PageHeader title="Supplier Bid Studio" /><Card><Empty title="This workspace belongs to supplier organisations" /></Card></>;
  if (empty) return <Card><Empty title="No published tenders yet" /></Card>;
  if (isLoading || !tender) return error ? <ErrorNote error={error} /> : <Spinner />;

  const data = compliance.data;
  const current = bid.data;
  const readiness = (version ? data?.readiness : current?.readiness?.mandatory_total != null ? current.readiness : data?.readiness) ?? null;
  const status = current?.status;
  const locked = !!status && !["draft", "approved_by_supplier"].includes(status);
  const findings = current?.findings ?? [];
  const hasRegister = tender.requirement_counts.approved > 0;

  return (
    <>
      <TenderHeader tender={tender} tenders={tenders} onSelect={(id) => { setVersion(null); select(id); }} actions={<>
        <Button icon={<Play className="h-4 w-4" />} disabled={!hasRegister || locked} loading={assess.pending} onClick={() => assess.start(`/supplier/tenders/${tender.id}/assess`)}>Assess eligibility</Button>
        <Button variant={status === "draft" || !status ? "primary" : "secondary"} icon={<PenLine className="h-4 w-4" />} disabled={!hasRegister || (!!status && status !== "draft")} loading={prepare.pending}
          onClick={() => prepare.start(`/supplier/tenders/${tender.id}/prepare-bid`)}>{current?.draft_sections.length ? "Redraft bid" : "Prepare bid draft"}</Button>
        {status === "draft" && !!current?.draft_sections.length && can("supplier:bid_approve") && <Button icon={<FileCheck2 className="h-4 w-4" />} loading={act.isPending} onClick={() => act.mutate("approve")}>Approve draft</Button>}
        {status === "approved_by_supplier" && can("supplier:bid_approve") && <>
          {!tender.public_source && <Button variant="primary" icon={<Lock className="h-4 w-4" />} loading={act.isPending} onClick={() => act.mutate("lodge")}>Lodge sealed bid</Button>}
          <Button loading={act.isPending} onClick={() => act.mutate("reopen")}>Reopen for editing</Button>
        </>}
        {bidId && <>
          <Button icon={<Download className="h-4 w-4" />} loading={exporting.isPending && exporting.variables === "docx"} onClick={() => exporting.mutate("docx")}>Response (DOCX)</Button>
          <Button icon={<Download className="h-4 w-4" />} loading={exporting.isPending && exporting.variables === "xlsx"} onClick={() => exporting.mutate("xlsx")}>Matrix and prices (XLSX)</Button>
        </>}
        <span className="ml-auto flex items-center gap-2 text-xs text-ink-soft">
          {status ? <>Bid <StatusBadge status={status} label={status === "submitted_sealed" ? "Lodged, sealed" : undefined} /></> : "No bid started"}
        </span>
      </>} />

      <div className="space-y-3">
        <ErrorNote error={assess.error ?? prepare.error ?? act.error ?? exporting.error ?? compliance.error} />
        {!hasRegister && (
          <Banner tone="blue" action={tender.public_source ? <Link to={`/app/workbench/${tender.id}`}><Button size="sm" variant="primary">Open in Workbench</Button></Link> : undefined}>
            {tender.public_source ? "This public notice has not been analysed yet. Analyse it in the Tender Workbench to build its requirements register, then come back to assess your eligibility."
              : "The procuring authority has not approved a requirements register for this tender yet, so it cannot be assessed."}
          </Banner>
        )}
        <WorkflowLive workflowId={assess.workflowId} onDone={assess.refresh} />
        <WorkflowLive workflowId={prepare.workflowId} onDone={prepare.refresh} />
        {current?.stale_reason && <Banner tone="amber">{current.stale_reason}</Banner>}
        {locked && <Banner tone="blue">{status === "submitted_sealed"
          ? "This bid is lodged with the procuring authority and sealed until bid opening. A lodged bid is never edited; exporting it remains available."
          : "This bid has been opened by the procuring authority. It is kept exactly as lodged; exporting it remains available."}</Banner>}
        {tender.public_source && status === "approved_by_supplier" && <Banner tone="blue">This tender is run on {tender.source_name}. Export the approved package and submit it there before the deadline; TENDEROS does not submit to external portals.</Banner>}

        {data && data.current_version > 1 && (
          <Card flush title={`Tender amended to version ${data.current_version}`} action={
            <div className="flex gap-1">
              <Button size="sm" variant={version === null ? "primary" : "ghost"} onClick={() => setVersion(null)}>Current result (v{data.current_version})</Button>
              <Button size="sm" variant={version !== null ? "primary" : "ghost"} onClick={() => setVersion(data.current_version - 1)}>Preserved result (v{data.current_version - 1})</Button>
            </div>}>
            {version !== null ? <p className="p-3 text-ink-soft">You are viewing the result recorded under version {version}. It is kept unchanged for reference.</p>
              : data.transitions.length ? <ul className="divide-y divide-line">{data.transitions.map((t) => <TransitionRow key={t.req_key} change={t} />)}</ul>
              : <p className="p-3 text-ink-soft">The amendment did not change any of your compliance statuses.</p>}
          </Card>
        )}

        {readiness ? (
          <>
            <KpiStrip>
              <Kpi color={PALETTE[2]} label="Mandatory verified" value={`${readiness.mandatory_verified} / ${readiness.mandatory_total}`} sub={`${readiness.mandatory_total ? Math.round((readiness.mandatory_verified / readiness.mandatory_total) * 100) : 0}% of mandatory`} />
              <Kpi color={PALETTE[7]} label="Mandatory missing" value={readiness.mandatory_missing} />
              <Kpi color={PALETTE[1]} label="Expired or conflicting" value={readiness.mandatory_expired + readiness.mandatory_conflicting} sub={`${readiness.mandatory_expired} expired · ${readiness.mandatory_conflicting} conflicting`} />
              <Kpi color={PALETTE[3]} label="Needing human review" value={readiness.needing_human_review} />
              <Kpi color={PALETTE[0]} label="Evidence coverage" value={`${readiness.evidence_coverage.covered} / ${readiness.evidence_coverage.total}`} sub="Requirements with a document" />
              <Kpi color={PALETTE[6]} label="Open critical findings" value={readiness.open_critical_findings} sub={titleCase(readiness.gate_result)} />
            </KpiStrip>
            <div className="grid gap-4 xl:grid-cols-12">
              <Tile title="Compliance by status" note="every assessed requirement" className="xl:col-span-9">
                <StackBar items={statusItems(readiness.status_counts, ["compliant", "not_applicable", "requires_verification", "partially_compliant", "missing", "expired", "conflicting"], titleCase)} />
              </Tile>
              <Tile title="Mandatory verified" className="xl:col-span-3">
                <Dial value={readiness.mandatory_total ? (readiness.mandatory_verified / readiness.mandatory_total) * 100 : null} label={`${readiness.mandatory_verified} of ${readiness.mandatory_total} mandatory requirements`}
                  color={readiness.mandatory_verified === readiness.mandatory_total ? "#0e9f6e" : PALETTE[3]} />
              </Tile>
            </div>
          </>
        ) : compliance.isLoading ? <Spinner /> : hasRegister && (
          <Card><Empty title="Not assessed yet">Run the eligibility assessment to map your evidence to each requirement. Statuses are decided by rules in code, never by a model.</Empty></Card>
        )}

        {data && (
          <>
            <Tabs value={tab} onChange={setTab} tabs={[
              { key: "matrix", label: "Compliance matrix", count: data.mappings.length }, { key: "evidence", label: "Evidence library", count: data.evidence.length },
              { key: "draft", label: "Draft response", count: current?.draft_sections.length }, { key: "price", label: "Price schedule" },
              { key: "findings", label: "Red Team findings", count: findings.length },
            ]} />
            {tab === "matrix" && (data.mappings.length ? <Matrix requirements={data.requirements} mappings={data.mappings} /> : <Card><Empty title="No compliance results for this version" /></Card>)}
            {tab === "evidence" && <EvidenceLibrary evidence={data.evidence} />}
            {tab === "draft" && (current ? <Draft bid={current} evidence={data.evidence} /> : <Card><Empty title="No bid started">Prepare a bid draft to create the bid workspace.</Empty></Card>)}
            {tab === "price" && (current ? (
              <div className="space-y-3">
                {current.status === "draft" && <PriceEditor key={current.id} bid={current} />}
                <Card flush title="Arithmetic check"><PriceTable check={current.price_check} declared={current.declared_total} /></Card>
              </div>
            ) : <Card><Empty title="No bid started">Prepare a bid draft to create the bid workspace, then enter your prices here.</Empty></Card>)}
            {tab === "findings" && (
              <Card title="Red Team / Integrity findings">
                {findings.length ? <ul className="space-y-2">{findings.map((f) => <FindingCard key={f.id} finding={f} />)}</ul> : <Empty title="No findings">The Red Team agent reviews the draft once it is prepared.</Empty>}
              </Card>
            )}
          </>
        )}
      </div>
    </>
  );
}
