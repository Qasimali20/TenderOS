import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { CheckCheck, Download, Play, Search, Send } from "lucide-react";
import { useEffect, useMemo, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";

import { api, auth } from "@/api/client";
import { useSession } from "@/app/session";
import { AmendmentPanel } from "@/components/AmendmentPanel";
import { EvidenceRefs, PageViewer, type PageTarget } from "@/components/PageViewer";
import { Dial, Kpi, PALETTE, Ring, Tile } from "@/components/bi";
import { TenderHeader } from "@/components/TenderHeader";
import { Badge, Banner, Button, Card, Empty, ErrorNote, KeyValues, ProvenanceTag, Spinner, StatusBadge, Tabs } from "@/components/ui";
import { WorkflowLive } from "@/components/WorkflowLive";
import { useLaunch, useSelectedTender } from "@/hooks/useTender";
import { dateTime, titleCase } from "@/lib/format";
import type { Finding, Requirement, Rubric, TenderDetail } from "@/types";

type Tab = "requirements" | "rubric" | "amendments" | "versions";

export function FindingCard({ finding }: { finding: Finding }) {
  return (
    <li className="rounded-md border border-line p-2.5">
      <div className="flex flex-wrap items-center gap-1.5">
        <StatusBadge status={finding.severity} label={`${titleCase(finding.severity)} severity`} />
        <Badge>{titleCase(finding.category)}</Badge>
        {finding.req_key && <span className="font-mono text-xs font-semibold">{finding.req_key}</span>}
        <span className="text-[11px] text-ink-faint">found by {finding.detector === "rule" ? "a deterministic rule" : titleCase(finding.detector).toLowerCase()}</span>
      </div>
      <p className="mt-1.5">{finding.description}</p>
      {finding.recommended_action && <p className="mt-1 text-[13px] text-ink-soft"><span className="font-medium text-ink">Recommended:</span> {finding.recommended_action}</p>}
      {!!finding.evidence_refs?.length && <div className="mt-1.5"><EvidenceRefs refs={finding.evidence_refs} /></div>}
    </li>
  );
}

function Requirements({ tender, editable }: { tender: TenderDetail; editable: boolean }) {
  const queryClient = useQueryClient();
  const [version, setVersion] = useState(tender.current_version);
  const [search, setSearch] = useState("");
  const [type, setType] = useState("");
  const [mandatoryOnly, setMandatoryOnly] = useState(false);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [target, setTarget] = useState<PageTarget | null>(null);
  useEffect(() => setVersion(tender.current_version), [tender.current_version]);

  const requirements = useQuery({
    queryKey: ["requirements", tender.id, version], queryFn: () => api.get<Requirement[]>(`/tenders/${tender.id}/requirements?version=${version}`),
  });
  const findings = useQuery({ queryKey: ["findings", tender.id], queryFn: () => api.get<Finding[]>(`/tenders/${tender.id}/findings`) });
  const patch = useMutation({
    mutationFn: ({ id, body }: { id: string; body: Record<string, unknown> }) => api.patch<Requirement>(`/tenders/${tender.id}/requirements/${id}`, body),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["requirements", tender.id] }); queryClient.invalidateQueries({ queryKey: ["tender", tender.id] }); },
  });

  const rows = requirements.data ?? [];
  const types = useMemo(() => [...new Set(rows.map((r) => r.requirement_type))].sort(), [rows]);
  const visible = useMemo(() => rows.filter((r) =>
    (!type || r.requirement_type === type) && (!mandatoryOnly || r.mandatory)
    && (!search || `${r.req_key} ${r.description} ${r.source_excerpt}`.toLowerCase().includes(search.toLowerCase()))), [rows, type, mandatoryOnly, search]);
  const selected = rows.find((r) => r.id === selectedId) ?? null;
  const documents = tender.documents.filter((d) => d.mime_type === "application/pdf");
  const shown = target ?? (documents[0] ? { documentId: documents[0].id, page: 1 } : null);

  const pick = (r: Requirement) => {
    setSelectedId(r.id);
    if (r.source_document_id && r.page_number) setTarget({ documentId: r.source_document_id, page: r.page_number, highlight: r.source_excerpt });
  };

  if (requirements.isLoading) return <Spinner />;
  if (!rows.length) {
    return <Card><Empty title="No requirements register yet">{tender.is_owner ? "Run the tender analysis. Agents extract requirements with page citations, then a person reviews and approves them." : tender.public_source ? "Use Analyse this tender above to build the register from the published documents." : "The procuring authority has not approved a requirements register for this tender yet."}</Empty></Card>;
  }
  const byType = Object.entries(rows.reduce<Record<string, number>>((acc, r) => ({ ...acc, [r.requirement_type]: (acc[r.requirement_type] ?? 0) + 1 }), {}))
    .sort((a, b) => b[1] - a[1]).map(([key, count]) => ({ key, count }));
  const verified = rows.filter((r) => r.extraction_status === "verified_citation").length;
  const selectedFindings = (findings.data ?? []).filter((f) => (selected ? f.req_key === selected.req_key : f.scope === "tender_document"));

  return (
    <>
    <div className="mb-4 grid gap-4 xl:grid-cols-12">
      <div className="grid grid-cols-2 gap-4 xl:col-span-4">
        <Kpi color={PALETTE[0]} label="Requirements" value={rows.length} sub={`${new Set(rows.map((r) => r.page_number)).size} pages cited`} />
        <Kpi color={PALETTE[6]} label="Mandatory" value={rows.filter((r) => r.mandatory).length} sub={`${rows.filter((r) => !r.mandatory).length} scored or optional`} />
        <Kpi color={PALETTE[3]} label="Need a human read" value={rows.filter((r) => r.extraction_status === "needs_review").length} sub="Flagged as ambiguous" />
        <Kpi color={PALETTE[1]} label="Removed or rejected" value={rows.filter((r) => r.change_type === "removed" || r.extraction_status === "rejected").length} />
      </div>
      <Tile title="What this tender asks for" note="click a type to filter the register" className="xl:col-span-5">
        <Ring centerLabel="Requirements" active={type ? [type] : []} onPick={(name) => setType(type === name ? "" : name)}
          items={byType.map((t) => ({ name: t.key, count: t.count, label: t.key.replace(/_/g, " ").replace(/^\w/, (c) => c.toUpperCase()) }))} />
      </Tile>
      <Tile title="Citation check" note="by code, against the page text" className="xl:col-span-3">
        <Dial value={(verified / rows.length) * 100} label={`${verified} of ${rows.length} quotes found on the cited page`} />
      </Tile>
    </div>
    <div className="grid gap-3 xl:h-[calc(100vh-240px)] xl:min-h-[560px] xl:grid-cols-[minmax(0,5fr)_minmax(0,4fr)_minmax(0,3fr)]">
      <div className="card h-[520px] overflow-hidden xl:h-auto"><PageViewer target={shown} documents={tender.documents} onNavigate={setTarget} /></div>

      <div className="card flex h-[520px] flex-col overflow-hidden xl:h-auto">
        <div className="space-y-2 border-b border-line p-2.5">
          <div className="flex gap-2">
            <label className="relative flex-1">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-4 w-4 text-ink-faint" />
              <input className="input h-8 pl-8" placeholder="Search requirements" aria-label="Search requirements" value={search} onChange={(e) => setSearch(e.target.value)} />
            </label>
            {tender.versions.length > 1 && (
              <select className="input h-8 w-28" aria-label="Tender version" value={version} onChange={(e) => { setVersion(Number(e.target.value)); setSelectedId(null); }}>
                {tender.versions.map((v) => <option key={v.id} value={v.version_number}>Version {v.version_number}</option>)}
              </select>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2 text-xs">
            <select className="input h-7 w-40 text-xs" aria-label="Requirement type" value={type} onChange={(e) => setType(e.target.value)}>
              <option value="">All types</option>{types.map((t) => <option key={t} value={t}>{titleCase(t)}</option>)}
            </select>
            <label className="inline-flex items-center gap-1.5"><input type="checkbox" checked={mandatoryOnly} onChange={(e) => setMandatoryOnly(e.target.checked)} />Mandatory only</label>
            <span className="ml-auto text-ink-faint">{visible.length} of {rows.length}</span>
          </div>
          {version !== tender.current_version && <Banner tone="amber">Version {version} is preserved for reference. The current version is {tender.current_version}.</Banner>}
        </div>
        <ul className="min-h-0 flex-1 divide-y divide-line overflow-y-auto scroll-thin">
          {visible.map((r) => (
            <li key={r.id}>
              <button type="button" onClick={() => pick(r)}
                className={clsx("block w-full px-3 py-2 text-left hover:bg-slate-50", r.id === selectedId && "bg-brand-50",
                  r.change_type === "removed" && "opacity-60", r.extraction_status === "rejected" && "opacity-50")}>
                <div className="flex flex-wrap items-center gap-1.5">
                  <span className="font-mono text-xs font-semibold">{r.req_key}</span>
                  <Badge>{titleCase(r.requirement_type)}</Badge>
                  {r.mandatory && <Badge tone="blue">Mandatory</Badge>}
                  {r.change_type !== "unchanged" && r.change_type !== "original" && <StatusBadge status={r.change_type} label={`${titleCase(r.change_type)} in v${version}`} />}
                  {r.extraction_status !== "verified_citation" && <StatusBadge status={r.extraction_status} />}
                  {r.page_number && <span className="ml-auto text-[11px] text-ink-faint">p.{r.page_number}</span>}
                </div>
                <p className={clsx("mt-1 text-[13px]", r.change_type === "removed" && "line-through")}>{r.description}</p>
              </button>
            </li>
          ))}
        </ul>
      </div>

      <div className="card h-[520px] overflow-y-auto p-3 scroll-thin xl:h-auto">
        {selected ? (
          <div className="space-y-3">
            <div className="flex flex-wrap items-center gap-1.5">
              <span className="font-mono text-sm font-semibold">{selected.req_key}</span>
              <StatusBadge status={selected.extraction_status} label={selected.extraction_status === "verified_citation" ? "Citation verified on page" : undefined} />
              <Badge tone={selected.approved && !tender.public_source ? "green" : "slate"}>{tender.public_source ? "From the published document" : selected.approved ? "Approved by authority" : "Not yet approved"}</Badge>
            </div>
            <div><div className="label mb-1">Original text{selected.page_number ? ` · page ${selected.page_number}` : ""}{selected.section ? ` · ${selected.section}` : ""}</div>
              <blockquote className="border-l-2 border-brand-500 bg-brand-50 px-2.5 py-1.5 text-[13px]">{selected.source_excerpt || "No excerpt recorded"}</blockquote></div>
            <div><div className="label mb-1">Normalised interpretation</div><p>{selected.description}</p></div>
            {selected.specification && <div><div className="label mb-1">Item specification</div><p className="whitespace-pre-wrap text-[13px] text-ink-soft">{selected.specification}</p></div>}
            <div><div className="label mb-1">Machine-checked rule</div><KeyValues data={selected.rule} /></div>
            {selected.review_note && <Banner tone="amber">{selected.review_note}</Banner>}
            {editable && version === tender.current_version && (
              <div className="rounded-md border border-line p-2.5">
                <div className="label mb-1.5">Review controls</div>
                <div className="flex flex-wrap gap-2">
                  <Button size="sm" loading={patch.isPending} onClick={() => patch.mutate({ id: selected.id, body: { mandatory: !selected.mandatory } })}>Mark as {selected.mandatory ? "optional" : "mandatory"}</Button>
                  <Button size="sm" loading={patch.isPending} onClick={() => patch.mutate({ id: selected.id, body: { rejected: selected.extraction_status !== "rejected" } })}>
                    {selected.extraction_status === "rejected" ? "Restore" : "Reject extraction"}
                  </Button>
                </div>
                <div className="mt-2"><ErrorNote error={patch.error} /></div>
              </div>
            )}
          </div>
        ) : <p className="text-ink-faint">Select a requirement to see its source text, the rule that code checks, and review controls.</p>}
        {selectedFindings.length > 0 && (
          <div className="mt-4"><div className="label mb-1.5">Agent findings</div><ul className="space-y-2">{selectedFindings.slice(0, 8).map((f) => <FindingCard key={f.id} finding={f} />)}</ul></div>
        )}
      </div>
    </div>
    </>
  );
}

function RubricTab({ tender }: { tender: TenderDetail }) {
  const { can } = useSession();
  const queryClient = useQueryClient();
  const rubric = useQuery({ queryKey: ["rubric", tender.id], queryFn: () => api.get<Rubric | null>(`/tenders/${tender.id}/rubric`) });
  const [weights, setWeights] = useState<Record<string, string>>({});
  const [passMark, setPassMark] = useState<string | null>(null);
  const done = () => { setWeights({}); setPassMark(null); queryClient.invalidateQueries({ queryKey: ["rubric", tender.id] }); queryClient.invalidateQueries({ queryKey: ["tender", tender.id] }); };
  const data = rubric.data;
  const save = useMutation({
    mutationFn: () => api.post<Rubric>(`/tenders/${tender.id}/rubric`, {
      selection_method: data!.selection_method, technical_total: data!.technical_total,
      pass_mark: passMark === null ? data!.pass_mark : passMark === "" ? null : Number(passMark),
      criteria: data!.criteria.map((c) => ({
        crit_key: c.crit_key, name: c.name, description: c.description, weight: Number(weights[c.crit_key] ?? c.weight),
        fact_key: c.fact_key ?? "manual", bands: c.bands, mandatory_gate: c.mandatory_gate,
      })),
    }),
    onSuccess: done,
  });
  const approve = useMutation({ mutationFn: () => api.post(`/tenders/${tender.id}/rubric/approve`), onSuccess: done });

  if (rubric.isLoading) return <Spinner />;
  if (!data) return <Card><Empty title="No evaluation rubric yet">{tender.is_owner ? "The tender analysis proposes a rubric from the published evaluation criteria." : "The rubric is visible once the authority approves it."}</Empty></Card>;
  const editable = tender.is_owner && data.status === "draft" && can("rubric:manage");
  const dirty = Object.keys(weights).length > 0 || passMark !== null;
  const sum = data.criteria.reduce((total, c) => total + Number(weights[c.crit_key] ?? c.weight), 0);

  return (
    <Card flush title={<span className="flex items-center gap-2">Evaluation rubric v{data.version}<StatusBadge status={data.status} label={data.status === "approved" ? "Approved and frozen" : undefined} /></span>}
      action={<>
        {editable && dirty && <Button size="sm" variant="primary" loading={save.isPending} onClick={() => save.mutate()}>Save draft</Button>}
        {tender.is_owner && data.status === "draft" && can("rubric:approve") && <Button size="sm" icon={<CheckCheck className="h-3.5 w-3.5" />} disabled={dirty} loading={approve.isPending} onClick={() => approve.mutate()}>Approve rubric</Button>}
      </>}>
      <div className="grid gap-3 border-b border-line p-4 text-[13px] md:grid-cols-4">
        <div><div className="label">Selection method</div>{data.selection_method}</div>
        <div><div className="label">Technical marks</div><span className={sum !== data.technical_total ? "font-semibold text-rose-700" : ""}>{sum}</span> of {data.technical_total}</div>
        <div><div className="label">Pass mark</div>
          {editable ? <input className="input h-7 w-24" type="number" aria-label="Pass mark" value={passMark ?? data.pass_mark ?? ""} onChange={(e) => setPassMark(e.target.value)} /> : data.pass_mark ?? "Not specified"}</div>
        <div><div className="label">Financial evaluation</div>{data.financial_formula?.basis ?? "Not specified in the tender: requires human configuration"}</div>
      </div>
      {(data.problems.length > 0 || save.error || approve.error) && (
        <div className="space-y-2 border-b border-line p-4">
          {data.problems.map((p) => <Banner key={p} tone="red">{p}</Banner>)}
          <ErrorNote error={save.error ?? approve.error} />
        </div>
      )}
      <div className="overflow-x-auto">
        <table className="w-full">
          <thead className="border-b border-line bg-slate-50"><tr>
            <th className="th">Criterion</th><th className="th w-24">Max marks</th><th className="th">Scoring bands (applied by code)</th><th className="th">Scored from</th><th className="th">Source</th>
          </tr></thead>
          <tbody className="divide-y divide-line">
            {data.criteria.map((c) => (
              <tr key={c.id}>
                <td className="td"><div className="font-medium"><span className="mr-1.5 font-mono text-xs text-ink-faint">{c.crit_key}</span>{c.name}</div>
                  {c.mandatory_gate && <Badge tone="red">Zero marks makes the bid non-responsive</Badge>}</td>
                <td className="td tabular-nums">{editable
                  ? <input className="input h-7 w-20" type="number" min={0} aria-label={`Marks for ${c.name}`} value={weights[c.crit_key] ?? c.weight} onChange={(e) => setWeights((w) => ({ ...w, [c.crit_key]: e.target.value }))} />
                  : c.weight}</td>
                <td className="td text-xs">{c.bands.length ? c.bands.map((b) => <div key={b.label}>{b.label}: <span className="font-mono">{b.op} {b.value}</span> gives {b.marks}</div>) : <span className="text-ink-faint">Scored manually by an evaluator</span>}</td>
                <td className="td text-xs">{c.fact_key && c.fact_key !== "manual" ? titleCase(c.fact_key) : "Evaluator judgement"}</td>
                <td className="td">{c.source_document_id && c.page_number
                  ? <EvidenceRefs refs={[{ document_id: c.source_document_id, page: c.page_number, title: "Tender", excerpt: c.source_excerpt }]} /> : <span className="text-xs text-ink-faint">Entered by the authority</span>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">{data.source_note} Once approved, the rubric can only change through an approved amendment.</p>
    </Card>
  );
}

function Versions({ tender }: { tender: TenderDetail }) {
  return (
    <div className="grid gap-4 xl:grid-cols-2">
      <Card title="Version history" flush>
        <ul className="divide-y divide-line">
          {[...tender.versions].reverse().map((v) => (
            <li key={v.id} className="px-4 py-3">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-semibold">Version {v.version_number}</span><StatusBadge status={v.status} />
                {v.version_number === tender.current_version && <Badge tone="blue">Current</Badge>}
                {v.amendment_id && <Badge tone="amber">Created by an amendment</Badge>}
              </div>
              <p className="mt-1 text-ink-soft">{v.change_summary || "Original tender documents."}</p>
              <div className="mt-1 text-xs text-ink-faint">Deadline {dateTime(v.deadline)}{v.approved_at && ` · approved ${dateTime(v.approved_at)}`} · {v.source_document_ids.length} source document{v.source_document_ids.length === 1 ? "" : "s"}</div>
            </li>
          ))}
        </ul>
        <p className="border-t border-line px-4 py-2 text-xs text-ink-faint">An approved version is immutable. Changes create a new version; the earlier one stays available.</p>
      </Card>
      <Card title="Documents" flush>
        <ul className="divide-y divide-line">
          {tender.documents.map((d) => (
            <li key={d.id} className="flex items-center justify-between gap-3 px-4 py-2.5">
              <div className="min-w-0">
                <div className="truncate font-medium">{d.filename}</div>
                <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-ink-faint">
                  <ProvenanceTag value={d.provenance} /><span>{titleCase(d.classification)}</span><span>{d.page_count} pages</span>
                  <span>{(d.size_bytes / 1024).toFixed(0)} KB</span><span className="font-mono" title={`SHA-256 ${d.sha256}`}>{d.sha256.slice(0, 12)}</span>
                  {d.retrieved_at && <span>retrieved {dateTime(d.retrieved_at)}</span>}
                </div>
                {d.processing_note && <div className="text-xs text-amber-700">{d.processing_note}</div>}
              </div>
              <a href={`/api/documents/${d.id}/download?access_token=${encodeURIComponent(auth.token ?? "")}`}><Button size="sm" icon={<Download className="h-3.5 w-3.5" />}>Original</Button></a>
            </li>
          ))}
        </ul>
      </Card>
    </div>
  );
}

export default function Workbench() {
  const { can, isSupplier } = useSession();
  const queryClient = useQueryClient();
  const { tender, tenders, select, isLoading, error, empty } = useSelectedTender("/app/workbench");
  const [params, setParams] = useSearchParams();
  const tab = (params.get("tab") as Tab) ?? "requirements";
  const analysis = useLaunch([["tender"], ["requirements"], ["rubric"], ["findings"], ["tenders"]]);
  const refresh = () => { for (const key of ["tender", "tenders", "requirements", "rubric", "discovery"]) queryClient.invalidateQueries({ queryKey: [key] }); };
  const approve = useMutation({ mutationFn: () => api.post(`/tenders/${tender!.id}/requirements/approve`), onSuccess: refresh });
  const publish = useMutation({ mutationFn: () => api.post(`/tenders/${tender!.id}/publish`), onSuccess: refresh });

  if (empty) return <Card><Empty title="No tenders are visible to this organisation">Sign in as the procurement officer and ingest the cached notices in Tender Discovery.</Empty></Card>;
  if (isLoading || !tender) return error ? <ErrorNote error={error} /> : <Spinner />;
  const owner = tender.is_owner;
  const draftVersion = tender.versions.at(-1)?.status === "draft";
  const counts = tender.requirement_counts;
  const canAnalysePublic = tender.public_source && counts.total === 0 && tender.documents.length > 0 && (can("supplier:bid") || can("admin"));

  return (
    <>
      <TenderHeader tender={tender} tenders={tenders} onSelect={select} actions={<>
        {owner && draftVersion && can("tender:manage") && (
          <Button variant={counts.total ? "secondary" : "primary"} icon={<Play className="h-4 w-4" />} loading={analysis.pending} onClick={() => analysis.start(`/tenders/${tender.id}/analyze`)}>
            {counts.total ? "Re-run tender analysis" : "Analyse tender"}
          </Button>
        )}
        {owner && tender.status === "analyzed" && can("tender:approve") && <>
          <Button icon={<CheckCheck className="h-4 w-4" />} loading={approve.isPending} onClick={() => approve.mutate()}>Approve requirements register</Button>
          <Button variant="primary" icon={<Send className="h-4 w-4" />} loading={publish.isPending} onClick={() => publish.mutate()}>Publish tender</Button>
        </>}
        {canAnalysePublic && (
          <Button variant="primary" icon={<Play className="h-4 w-4" />} loading={analysis.pending} onClick={() => analysis.start(`/tenders/${tender.id}/analyze`)}>Analyse this tender</Button>
        )}
        {isSupplier && counts.approved > 0 && <Link to={`/app/bid-studio/${tender.id}`}><Button variant="primary">Assess and prepare a bid</Button></Link>}
        <span className="ml-auto text-xs text-ink-soft">
          {counts.total} requirements · {counts.mandatory} mandatory · {counts.approved} approved{counts.needs_review > 0 && ` · ${counts.needs_review} need review`}
          {tender.rubric_status && ` · rubric ${tender.rubric_status}`}
        </span>
      </>} />
      <div className="mb-3 space-y-2">
        <ErrorNote error={analysis.error ?? approve.error ?? publish.error} />
        <WorkflowLive workflowId={analysis.workflowId} onDone={analysis.refresh} />
        {tender.public_source && (
          <Banner tone="blue">
            This notice is published on {tender.source_name}. {counts.total > 0
              ? "Its requirements register was extracted by TENDEROS from the published documents and is not confirmed by the procuring agency. Check the cited page before relying on a requirement."
              : tender.documents.length ? "It has not been analysed yet. Analysis reads the bidding documents and builds a requirements register with page citations; it takes a few minutes."
              : "No bidding document is attached to the notice, so it cannot be analysed here."} Bids are submitted on the source portal.
          </Banner>
        )}
        {owner && !!tender.pending_approvals?.length && (
          <Banner tone="amber">Waiting for a human decision: {tender.pending_approvals.map((a) => titleCase(a.gate).toLowerCase()).join(", ")}.</Banner>
        )}
      </div>
      <Tabs value={tab} onChange={(key) => setParams(key === "requirements" ? {} : { tab: key }, { replace: true })} tabs={[
        { key: "requirements", label: "Requirements", count: counts.total }, { key: "rubric", label: "Evaluation rubric" },
        { key: "amendments", label: "Amendments" }, { key: "versions", label: "Versions & documents", count: tender.versions.length },
      ]} />
      <div className="mt-3">
        {tab === "requirements" && <Requirements key={tender.id} tender={tender} editable={owner && draftVersion && can("tender:approve")} />}
        {tab === "rubric" && <RubricTab key={tender.id} tender={tender} />}
        {tab === "amendments" && <AmendmentPanel key={tender.id} tender={tender} />}
        {tab === "versions" && <Versions tender={tender} />}
      </div>
    </>
  );
}
