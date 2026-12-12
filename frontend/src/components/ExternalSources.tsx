import { useQuery } from "@tanstack/react-query";
import { ExternalLink, Radar, Search, ShieldCheck } from "lucide-react";
import { useState, type FormEvent } from "react";

import { api } from "@/api/client";
import { Badge, Button, Card, Empty, ErrorNote, Spinner, type Tone } from "@/components/ui";
import { dateTime } from "@/lib/format";

interface Source {
  handle: string; name: string; kind: string; endpoint: string; record_url: string; publisher_verified: boolean;
  declared: { summary: string; publisher: string; protocols: string[] };
  observed: { status: string; status_reason: string; last_ok_at: string | null };
}
interface OwnRecord {
  handle: string; record_url: string;
  observed: { status: string | null; status_reason: string; last_probed_at: string | null; success_rate_30d: number | null; median_ms: number | null };
  tool_surface: { tool_count: number | null; hash: string | null };
}
interface ExternalSourcesResponse {
  available: boolean; detail?: string; sources: Source[]; own_record: OwnRecord | null; provenance?: string;
}

const STATUS: Record<string, [string, Tone]> = {
  live: ["Live", "green"], recently_observed: ["Seen this week", "amber"], unavailable: ["Unavailable", "red"], unknown: ["Not checked", "slate"],
};

/** Tender-data tools beyond TENDEROS's own connectors, found through the Wellknown index.
 *  What a publisher declares and what the index observed are shown in separate columns, on purpose. */
export function ExternalSources() {
  const [draft, setDraft] = useState("");
  const [query, setQuery] = useState("");
  const result = useQuery({
    queryKey: ["external-sources", query],
    queryFn: () => api.get<ExternalSourcesResponse>(`/discovery/external-sources?q=${encodeURIComponent(query)}`),
    staleTime: 5 * 60_000,
  });
  const submit = (event: FormEvent) => { event.preventDefault(); setQuery(draft.trim()); };
  const data = result.data;
  const own = data?.own_record;

  return (
    <Card
      title={<span className="flex items-center gap-2"><Radar size={16} className="text-brand-600" />Tender sources beyond our connectors</span>}
      action={<a href="https://wellknown.network" target="_blank" rel="noreferrer noopener" className="text-[12px] text-ink-faint hover:text-brand-600">via the Wellknown index</a>}
      flush
    >
      <div className="border-b border-line px-5 py-3">
        <p className="mb-2.5 max-w-3xl text-[13px] text-ink-soft">
          TENDEROS reads PPRA, the World Bank and TED itself. For other places, this asks a public index which tender-data
          tools are responding right now. Nothing here is connected automatically: a person decides whether to use one.
        </p>
        <form onSubmit={submit} className="flex max-w-xl items-center gap-2">
          <div className="relative flex-1">
            <Search size={15} className="pointer-events-none absolute left-2.5 top-2.5 text-ink-faint" />
            <input className="input pl-8" value={draft} onChange={(e) => setDraft(e.target.value)} maxLength={120}
              placeholder="Country, region or sector, e.g. United Kingdom" aria-label="Country, region or sector" />
          </div>
          <Button type="submit" variant="secondary" loading={result.isFetching}>Search the index</Button>
        </form>
      </div>

      {result.isLoading ? <div className="p-5"><Spinner label="Asking the index" /></div>
        : result.isError ? <div className="p-5"><ErrorNote error={result.error} /></div>
        : !data?.available ? <div className="p-5"><Empty title="The index is not reachable right now">{data?.detail}</Empty></div>
        : data.sources.length === 0 ? <div className="p-5"><Empty title="No responding tools found">Try a broader place or sector.</Empty></div>
        : (
          <div className="overflow-x-auto">
            <table className="w-full">
              <thead><tr className="border-b border-line">
                <th className="th">Tool</th><th className="th">Declared by its publisher</th><th className="th">Observed by the index</th><th className="th" />
              </tr></thead>
              <tbody>
                {data.sources.map((s) => {
                  const [label, tone] = STATUS[s.observed.status] ?? [s.observed.status, "slate" as Tone];
                  return (
                    <tr key={s.handle} className="border-b border-line last:border-0">
                      <td className="td w-56">
                        <div className="font-medium">{s.name}</div>
                        <div className="text-[12px] text-ink-faint">{s.declared.publisher || "Publisher not stated"}</div>
                      </td>
                      <td className="td text-ink-soft">{s.declared.summary || "No description"}</td>
                      <td className="td w-64">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <Badge tone={tone}>{label}</Badge>
                          {s.publisher_verified
                            ? <Badge tone="blue"><ShieldCheck size={11} />Publisher verified</Badge>
                            : <Badge tone="slate">Publisher not verified</Badge>}
                        </div>
                        <div className="mt-1 text-[12px] text-ink-faint">{s.observed.status_reason}</div>
                      </td>
                      <td className="td w-10 text-right">
                        <a href={s.record_url} target="_blank" rel="noreferrer noopener" title="Open the index record" className="text-ink-faint hover:text-brand-600"><ExternalLink size={15} /></a>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}

      {own && (
        <div className="flex flex-wrap items-center gap-x-4 gap-y-1 border-t border-line bg-canvas px-5 py-2.5 text-[12px] text-ink-soft">
          <span className="font-medium text-ink">Our own tool server, as the index sees it</span>
          <Badge tone={(STATUS[own.observed.status ?? ""] ?? ["", "slate"])[1] as Tone}>{(STATUS[own.observed.status ?? ""] ?? [own.observed.status ?? "Unknown"])[0]}</Badge>
          {own.tool_surface.tool_count != null && <span>{own.tool_surface.tool_count} tools observed</span>}
          {own.observed.median_ms != null && <span>{own.observed.median_ms} ms median response</span>}
          {own.observed.last_probed_at && <span>checked {dateTime(own.observed.last_probed_at)}</span>}
          {own.tool_surface.hash && <span className="font-mono" title="Hash of the observed tool definitions. It changes if the tools change.">surface {own.tool_surface.hash.slice(0, 10)}</span>}
          <a href={own.record_url} target="_blank" rel="noreferrer noopener" className="text-brand-600 hover:underline">Open record</a>
        </div>
      )}
    </Card>
  );
}
