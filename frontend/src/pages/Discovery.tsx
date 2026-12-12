import { keepPreviousData, useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { ExternalLink, FilePlus2, RefreshCw, Search, Sparkles } from "lucide-react";
import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";

import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { cell, cellHead, DaysBadge, Kpi, KpiStrip, PALETTE, Tile } from "@/components/bi";
import { ExternalSources } from "@/components/ExternalSources";
import { Badge, Button, Card, Empty, ErrorNote, Modal, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { WorkflowLive } from "@/components/WorkflowLive";
import { useLaunch } from "@/hooks/useTender";
import { dateTime, money, titleCase } from "@/lib/format";
import type { Opportunity, OpportunityMatch, SourceState, Tender } from "@/types";

const STATUSES = ["", "draft", "analyzed", "published", "bids_opened", "evaluated"];

function useDebounced<T>(value: T, ms = 300): T {
  const [debounced, setDebounced] = useState(value);
  useEffect(() => { const id = setTimeout(() => setDebounced(value), ms); return () => clearTimeout(id); }, [value, ms]);
  return debounced;
}

function MatchPanel({ match }: { match: OpportunityMatch }) {
  const screening = match.eligibility_screening;
  return (
    <div className="mt-3 grid gap-3 rounded-md border border-line bg-slate-50 p-3 md:grid-cols-2">
      <div>
        <div className="mb-1 flex flex-wrap items-center gap-1.5">
          <span className="label">Relevance</span>
          <StatusBadge status={match.relevance === "high" ? "high_relevance" : match.relevance} label={`${titleCase(match.relevance)} relevance`} />
          <Badge>{titleCase(match.preparation_complexity)} preparation effort</Badge>
        </div>
        <ul className="space-y-0.5 text-[13px]">
          {match.reasons_for.map((r) => <li key={r} className="flex gap-1.5"><span className="text-emerald-600">+</span>{r}</li>)}
          {match.reasons_against.map((r) => <li key={r} className="flex gap-1.5"><span className="text-rose-600">−</span>{r}</li>)}
        </ul>
      </div>
      <div>
        <div className="mb-1 flex items-center gap-1.5">
          <span className="label">Eligibility screening</span>
          <StatusBadge status={screening.status} />
        </div>
        <p className="text-[13px] text-ink-soft">{screening.note}</p>
        {!!screening.without_evidence?.length && (
          <ul className="mt-1 list-disc pl-4 text-xs text-ink-soft">
            {screening.without_evidence.slice(0, 4).map((r) => <li key={r.req_key}><span className="font-mono">{r.req_key}</span> {r.description}</li>)}
          </ul>
        )}
        <p className="mt-1 text-[11px] text-ink-faint">Relevance is a similarity judgement. Eligibility is checked separately against each mandatory condition.</p>
      </div>
    </div>
  );
}

const SHORT_SOURCE: Record<string, string> = { "PPRA EPMS (Pakistan)": "PPRA", "World Bank procurement notices": "World Bank", "TED (EU public procurement)": "TED (EU)" };

/** One tender as a table row. For suppliers the row opens to show why it matched and the eligibility screening. */
function TenderRow({ tender, match, isSupplier }: { tender: Tender; match?: OpportunityMatch | null; isSupplier: boolean }) {
  const [open, setOpen] = useState(false);
  const days = tender.deadline ? Math.floor((new Date(tender.deadline).getTime() - Date.now()) / 86_400_000) : null;
  const closed = days != null && days < 0;
  return (
    <>
      <tr className={`border-t border-slate-100 hover:bg-blue-50/50 ${closed ? "opacity-60" : ""}`}>
        <td className={`${cell} whitespace-nowrap`}><DaysBadge days={closed ? null : days} /><span className="ml-2 text-slate-600">{dateTime(tender.deadline, false)}</span></td>
        <td className={`${cell} w-full max-w-0`}>
          <Link to={`/app/workbench/${tender.id}`} className="block truncate font-medium text-slate-900 hover:text-blue-700" title={tender.title}>{tender.title}</Link>
          <span className="block truncate text-[12px] text-slate-500"><span className="font-mono text-[11px] text-slate-400">{tender.reference_number}</span> · {tender.buyer_name}</span>
        </td>
        <td className={`${cell} whitespace-nowrap text-slate-600`}>{SHORT_SOURCE[tender.source_name ?? ""] ?? tender.source_name ?? "TENDEROS"}</td>
        <td className={`${cell} whitespace-nowrap text-slate-600`}>{(tender.category || "-").split(" / ")[0]}</td>
        <td className={`${cell} whitespace-nowrap text-slate-600`}>{tender.location || "-"}</td>
        <td className={`${cell} whitespace-nowrap text-right tabular-nums text-slate-700`}>{tender.bid_security != null ? money(tender.bid_security) : ""}</td>
        {isSupplier && (
          <td className={`${cell} whitespace-nowrap`}>
            {match ? <button type="button" onClick={() => setOpen((v) => !v)} className="inline-flex items-center gap-1" aria-expanded={open}>
              <StatusBadge status={match.relevance === "high" ? "high_relevance" : match.relevance} label={`${titleCase(match.relevance)} fit`} />
              <span className="text-[11.5px] font-medium text-blue-700">{open ? "Hide" : "Why"}</span>
            </button> : <span className="text-[12px] text-slate-400">Not matched</span>}
          </td>
        )}
        {!isSupplier && <td className={`${cell} whitespace-nowrap`}>{tender.status !== "published" ? <StatusBadge status={tender.status} /> : <span className="text-[12px] text-slate-400">Published</span>}{tender.current_version > 1 && <Badge tone="amber" className="ml-1.5">v{tender.current_version}</Badge>}</td>}
        <td className={`${cell} whitespace-nowrap text-right`}>
          <span className="inline-flex gap-1.5">
            {tender.source_url && <a href={tender.source_url} target="_blank" rel="noreferrer noopener" title="Open the source notice" className="grid h-7 w-7 place-items-center rounded-lg border border-slate-200 text-slate-500 hover:bg-slate-50"><ExternalLink className="h-3.5 w-3.5" /></a>}
            {isSupplier && <Link to={`/app/bid-studio/${tender.id}`}><Button size="sm">Bid Studio</Button></Link>}
            <Link to={`/app/workbench/${tender.id}`}><Button size="sm" variant="primary">Open</Button></Link>
          </span>
        </td>
      </tr>
      {open && match && <tr className="bg-slate-50"><td colSpan={8} className="px-5 pb-4"><MatchPanel match={match} /></td></tr>}
    </>
  );
}

function NewTender({ onClose }: { onClose: () => void }) {
  const navigate = useNavigate();
  const queryClient = useQueryClient();
  const create = useMutation({
    mutationFn: async (form: FormData) => {
      const files = form.getAll("files").filter((f): f is File => f instanceof File && f.size > 0);
      const deadline = String(form.get("deadline") || "");
      const value = String(form.get("estimated_value") || "");
      const tender = await api.post<Tender>("/tenders", {
        title: form.get("title"), reference_number: form.get("reference_number"), buyer_name: form.get("buyer_name") || "",
        category: form.get("category") || "", location: form.get("location") || "", procedure: form.get("procedure") || "",
        description: form.get("description") || "", deadline: deadline ? new Date(deadline).toISOString() : null,
        estimated_value: value ? Number(value) : null,
      });
      for (const file of files) {
        const upload = new FormData();
        upload.append("file", file);
        await api.upload(`/tenders/${tender.id}/documents`, upload);
      }
      return tender;
    },
    onSuccess: (tender) => { queryClient.invalidateQueries({ queryKey: ["tenders"] }); queryClient.invalidateQueries({ queryKey: ["discovery"] }); navigate(`/app/workbench/${tender.id}`); },
  });
  const submit = (e: FormEvent<HTMLFormElement>) => { e.preventDefault(); create.mutate(new FormData(e.currentTarget)); };
  return (
    <Modal title="New tender" onClose={onClose}>
      <form onSubmit={submit} className="grid gap-3 sm:grid-cols-2">
        <label className="block sm:col-span-2"><span className="label">Title</span><input className="input mt-1" name="title" required minLength={3} maxLength={400} /></label>
        <label className="block"><span className="label">Reference number</span><input className="input mt-1" name="reference_number" required maxLength={120} /></label>
        <label className="block"><span className="label">Procuring office</span><input className="input mt-1" name="buyer_name" maxLength={300} /></label>
        <label className="block"><span className="label">Category</span><input className="input mt-1" name="category" placeholder="Goods / IT equipment" /></label>
        <label className="block"><span className="label">Location</span><input className="input mt-1" name="location" /></label>
        <label className="block"><span className="label">Procedure</span><input className="input mt-1" name="procedure" placeholder="Single stage, two envelope" /></label>
        <label className="block"><span className="label">Estimated value (PKR)</span><input className="input mt-1" name="estimated_value" type="number" min={0} /></label>
        <label className="block sm:col-span-2"><span className="label">Submission deadline</span><input className="input mt-1" name="deadline" type="datetime-local" /></label>
        <label className="block sm:col-span-2"><span className="label">Description</span><textarea className="input mt-1 h-20 py-2" name="description" maxLength={4000} /></label>
        <label className="block sm:col-span-2"><span className="label">Bidding documents (PDF, DOCX, XLSX)</span>
          <input className="mt-1 block w-full text-[13px]" name="files" type="file" multiple required accept=".pdf,.docx,.xlsx" />
          <span className="mt-1 block text-xs text-ink-faint">The tender starts as a private draft. Nothing is visible to suppliers until you approve and publish it.</span></label>
        <div className="sm:col-span-2"><ErrorNote error={create.error} /></div>
        <div className="flex justify-end gap-2 sm:col-span-2"><Button onClick={onClose}>Cancel</Button><Button type="submit" variant="primary" loading={create.isPending}>Create draft and upload</Button></div>
      </form>
    </Modal>
  );
}

/** Reads the state of the public notice source, and refreshes the tender list when a running check ends. */
function useSource(enabled: boolean) {
  const queryClient = useQueryClient();
  const source = useQuery({
    queryKey: ["sources"], queryFn: () => api.get<SourceState>("/discovery/sources"), enabled,
    refetchInterval: (query) => (query.state.data?.running ? 4_000 : 60_000),
  });
  const wasRunning = useRef(false);
  useEffect(() => {
    const running = !!source.data?.running;
    if (running || wasRunning.current) for (const key of ["discovery", "tenders", "opportunities"]) queryClient.invalidateQueries({ queryKey: [key] });
    wasRunning.current = running;
  }, [source.data?.running, source.data?.added, queryClient]);
  return source;
}

export default function Discovery() {
  const { isSupplier, isAuthority, can } = useSession();
  const [creating, setCreating] = useState(false);
  const source = useSource(!isAuthority);
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const closing = searchParams.get("closing") ?? "";
  const [filters, setFilters] = useState({ q: "", category: "", location: "", buyer: "", status: "", deadline_before: "", min_value: "", source: "", open_only: true });
  const debounced = useDebounced(filters);
  const body = useMemo(() => ({
    q: debounced.q || null, category: debounced.category || null, location: debounced.location || null,
    buyer: debounced.buyer || null, status: debounced.status || null, source: debounced.source || null, open_only: debounced.open_only,
    deadline_before: closing ? new Date(`${closing}T23:59:59`).toISOString() : debounced.deadline_before ? new Date(`${debounced.deadline_before}T23:59:59`).toISOString() : null,
    deadline_after: closing ? new Date(`${closing}T00:00:00`).toISOString() : null,
    min_value: debounced.min_value ? Number(debounced.min_value) : null,
  }), [debounced, closing]);

  const results = useQuery({ queryKey: ["discovery", body], queryFn: () => api.post<Tender[]>("/discovery/search", body), placeholderData: keepPreviousData });
  const opportunities = useQuery({ queryKey: ["opportunities"], queryFn: () => api.get<Opportunity[]>("/discovery/opportunities"), enabled: isSupplier });
  const matches = useMemo(() => new Map((opportunities.data ?? []).map((o) => [o.id, o.match])), [opportunities.data]);
  const matching = useLaunch([["opportunities"]]);
  const sync = useMutation({
    mutationFn: () => api.post("/discovery/sync"),
    onSuccess: () => setTimeout(() => queryClient.invalidateQueries({ queryKey: ["sources"] }), 1500),
  });

  const rank = (t: Tender) => ({ high: 0, medium: 1, low: 2 }[matches.get(t.id)?.relevance ?? ""] ?? 3);
  const rows = useMemo(() => [...(results.data ?? [])].sort((a, b) => rank(a) - rank(b)), [results.data, matches]); // eslint-disable-line react-hooks/exhaustive-deps
  const set = (key: keyof typeof filters) => (e: { target: { value: string } }) => setFilters((f) => ({ ...f, [key]: e.target.value }));

  return (
    <>
      <PageHeader title={isAuthority ? "Our Tenders" : "Tender Discovery"}
        subtitle={isAuthority ? "Tenders your authority runs on TENDEROS. Drafts are private until published."
          : "Open tenders from PPRA, the World Bank and TED, and tenders published here by procuring authorities."}
        actions={<>
          {can("supplier:bid") && <Button variant="primary" icon={<Sparkles className="h-4 w-4" />} loading={matching.pending || undefined} onClick={() => matching.start("/discovery/match")}>Match to our profile</Button>}
          {!isAuthority && <Button icon={<RefreshCw className={`h-4 w-4 ${source.data?.running ? "animate-spin" : ""}`} />} disabled={source.data?.running} loading={sync.isPending} onClick={() => sync.mutate()}>Check sources for new notices</Button>}
          {can("tender:manage") && <Button variant="primary" icon={<FilePlus2 className="h-4 w-4" />} onClick={() => setCreating(true)}>New tender</Button>}
        </>} />
      {creating && <NewTender onClose={() => setCreating(false)} />}
      <div className="space-y-3">
        <ErrorNote error={matching.error ?? sync.error ?? results.error} />
        {!isAuthority && source.data && (
          <div className="flex flex-wrap items-center gap-2 text-xs text-ink-soft">
            {source.data.sources.map((src) => (
              <span key={src.key} title={src.error ? `Last check failed: ${src.error}` : src.checked_at ? `Last checked ${dateTime(src.checked_at)}` : ""}
                className="inline-flex items-center gap-1.5 rounded-full border border-line bg-white px-2.5 py-1">
                <span className={`h-1.5 w-1.5 rounded-full ${src.error ? "bg-amber-500" : "bg-emerald-500"}`} />{src.name}
                <span className="font-semibold tabular-nums text-ink">{src.tenders}</span>
              </span>
            ))}
            <span className="text-ink-faint">
              {source.data.running ? `Reading new notices: ${source.data.added} added so far. Documents are downloaded and indexed, so this takes a few minutes.`
                : source.data.finished_at ? `Last checked ${dateTime(source.data.finished_at)}` : ""}
            </span>
          </div>
        )}
        <WorkflowLive workflowId={matching.workflowId} onDone={matching.refresh} />
        <KpiStrip>
          <Kpi color={PALETTE[0]} label={isAuthority ? "Tenders" : "Tenders in view"} value={rows.length} />
          <Kpi color={PALETTE[7]} label="Closing in 7 days" value={rows.filter((t) => t.deadline && new Date(t.deadline).getTime() > Date.now() && new Date(t.deadline).getTime() <= Date.now() + 7 * 86_400_000).length} />
          <Kpi color={PALETTE[2]} label="Buyers" value={new Set(rows.map((t) => t.buyer_name)).size} />
          {isSupplier ? <>
            <Kpi color={PALETTE[6]} label="Matched to our profile" value={rows.filter((t) => matches.get(t.id)).length} sub={`${rows.filter((t) => matches.get(t.id)?.relevance === "high").length} high fit`} />
            <Kpi color={PALETTE[3]} label="Screening: no gaps found" value={rows.filter((t) => matches.get(t.id)?.eligibility_screening.status === "no_gaps_found").length} />
            <Kpi color={PALETTE[1]} label="Not matched yet" value={rows.filter((t) => !matches.get(t.id)).length} sub="Run matching" />
          </> : <>
            <Kpi color={PALETTE[6]} label="Sources" value={new Set(rows.map((t) => t.source_name ?? "TENDEROS")).size} />
            <Kpi color={PALETTE[3]} label="State a bid security" value={rows.filter((t) => t.bid_security != null).length} />
            <Kpi color={PALETTE[1]} label="Amended" value={rows.filter((t) => t.current_version > 1).length} sub="Version 2 or later" />
          </>}
        </KpiStrip>
        {closing && (
          <div className="flex items-center justify-between rounded-lg border border-brand-100 bg-brand-50 px-4 py-2.5 text-brand-900">
            <span>Showing tenders closing on <strong>{new Date(`${closing}T00:00:00`).toLocaleDateString("en-GB", { weekday: "long", day: "numeric", month: "long", year: "numeric" })}</strong></span>
            <Button size="sm" onClick={() => setSearchParams({}, { replace: true })}>Show all</Button>
          </div>
        )}
        <Card>
          <div className="grid items-center gap-2 md:grid-cols-3 xl:grid-cols-6">
            <label className="relative md:col-span-3 xl:col-span-2">
              <Search className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-ink-faint" />
              <input className="input pl-8" placeholder="Search title, reference, buyer" aria-label="Keywords" value={filters.q} onChange={set("q")} />
            </label>
            <input className="input" placeholder="Category" aria-label="Category" value={filters.category} onChange={set("category")} />
            <input className="input" placeholder="Location" aria-label="Location" value={filters.location} onChange={set("location")} />
            <input className="input" placeholder="Buyer" aria-label="Buyer" value={filters.buyer} onChange={set("buyer")} />
            <input className="input" type="date" title="Deadline on or before" aria-label="Deadline on or before" value={filters.deadline_before} onChange={set("deadline_before")} />
            {!isAuthority && (
              <select className="input md:col-span-2 xl:col-span-2" aria-label="Source" value={filters.source} onChange={set("source")}>
                <option value="">All sources</option>
                {source.data?.sources.map((src) => <option key={src.key} value={src.name}>{src.name}</option>)}
              </select>
            )}
            <label className="inline-flex items-center gap-2 text-[13px] text-ink-soft">
              <input type="checkbox" checked={filters.open_only} onChange={(e) => setFilters((f) => ({ ...f, open_only: e.target.checked }))} />Open tenders only
            </label>
            <input className="input" type="number" min={0} placeholder="Min value (PKR)" aria-label="Minimum estimated value" value={filters.min_value} onChange={set("min_value")} />
            {isAuthority && (
              <select className="input" aria-label="Status" value={filters.status} onChange={set("status")}>
                {STATUSES.map((s) => <option key={s} value={s}>{s ? titleCase(s) : "Any status"}</option>)}
              </select>
            )}
          </div>
        </Card>
        {results.isLoading ? <Spinner /> : rows.length ? (
          <Tile flush title={isAuthority ? "Tenders" : "Open tenders"} note={`${rows.length} shown${isSupplier ? " · best fit first" : ""}`}>
            <div className="overflow-x-auto">
              <table className="w-full">
                <thead><tr className="border-b border-slate-100">
                  <th className={cellHead}>Closes</th><th className={cellHead}>Tender</th><th className={cellHead}>Source</th><th className={cellHead}>Type</th><th className={cellHead}>Location</th>
                  <th className={`${cellHead} text-right`}>Bid security</th><th className={cellHead}>{isSupplier ? "Fit" : "Status"}</th><th className={cellHead} />
                </tr></thead>
                <tbody>{rows.map((t) => <TenderRow key={t.id} tender={t} match={matches.get(t.id)} isSupplier={isSupplier} />)}</tbody>
              </table>
            </div>
          </Tile>
        ) : <Card><Empty title={isAuthority ? "No tenders yet" : "No tenders match"}>{isAuthority ? "Create your first tender and upload its bidding documents." : "Clear a filter, or check the sources for new notices."}</Empty></Card>}
        <ExternalSources />
      </div>
    </>
  );
}
