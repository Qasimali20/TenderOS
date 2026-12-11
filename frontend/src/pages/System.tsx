import { useQuery } from "@tanstack/react-query";

import { api } from "@/api/client";
import { useSession } from "@/app/session";
import { Banner, Card, ErrorNote, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { dateTime, titleCase } from "@/lib/format";
import type { Health, SourceState } from "@/types";

const MODEL_ROLE: Record<string, string> = {
  llm: "Agent reasoning", reasoning: "Difficult interpretation and critique", vision: "Visually complex pages",
  ocr: "Scanned documents", embedding: "Semantic retrieval", reranker: "Evidence reranking",
};

export default function System() {
  const { me } = useSession();
  const health = useQuery({ queryKey: ["health"], queryFn: () => api.get<Health>("/health"), refetchInterval: 30_000 });
  const source = useQuery({ queryKey: ["sources"], queryFn: () => api.get<SourceState>("/discovery/sources"), refetchInterval: 10_000 });
  const live = health.data?.effective_inference === "live";
  return (
    <>
      <PageHeader title="System Status" subtitle="The services behind your workspace." />
      <div className="grid gap-4 xl:grid-cols-2">
        <Card title="Model services">
          {health.isLoading ? <Spinner /> : health.data ? (
            <>
              <Banner tone={live ? "green" : "amber"}>
                {live ? "Agents run on models hosted on TENDEROS infrastructure. Your documents are not sent to any external AI service."
                  : "The model service is not reachable. Agent workflows will fail until it is back; nothing is invented in its place."}
              </Banner>
              <table className="mt-3 w-full">
                <tbody className="divide-y divide-line">
                  {Object.entries(health.data.models).map(([key, model]) => (
                    <tr key={key}>
                      <td className="py-1.5 pr-3 font-medium">{MODEL_ROLE[key] ?? titleCase(key)}</td>
                      <td className="py-1.5 pr-3 font-mono text-xs text-ink-soft">{model.model ?? "not configured"}</td>
                      <td className="py-1.5 text-right"><StatusBadge status={model.status === "ok" ? "ok" : model.status === "not_configured" ? "draft" : "failed"} label={model.status === "ok" ? "Reachable" : titleCase(model.status)} /></td>
                    </tr>
                  ))}
                  <tr><td className="py-1.5 font-medium">Database</td><td /><td className="py-1.5 text-right"><StatusBadge status={health.data.database === "ok" ? "ok" : "failed"} label={titleCase(health.data.database)} /></td></tr>
                  <tr><td className="py-1.5 font-medium">Document storage</td><td /><td className="py-1.5 text-right"><StatusBadge status={health.data.document_storage === "ok" ? "ok" : "failed"} label={titleCase(health.data.document_storage)} /></td></tr>
                </tbody>
              </table>
            </>
          ) : <ErrorNote error={health.error} />}
        </Card>

        <div className="space-y-4">
          <Card title="Public tender sources" action={source.data?.running ? <StatusBadge status="running" label="Reading new notices" /> : undefined}>
            {source.data ? (
              <table className="w-full">
                <tbody className="divide-y divide-line">
                  {source.data.sources.map((src) => (
                    <tr key={src.key}>
                      <td className="py-2 pr-3 font-medium">{src.name}</td>
                      <td className="py-2 pr-3 text-right tabular-nums">{src.tenders} notices</td>
                      <td className="py-2 pr-3 text-xs text-ink-soft">{src.checked_at ? `checked ${dateTime(src.checked_at)}` : "not checked since start"}</td>
                      <td className="py-2 text-right"><StatusBadge status={src.error ? "failed" : "ok"} label={src.error ? "Unreachable" : "Connected"} /></td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : source.isLoading ? <Spinner /> : <ErrorNote error={source.error} />}
            <p className="mt-3 text-xs text-ink-faint">Only publicly listed notices are read, through each source's public listing or API, one request at a time. Documents are stored with their source address, retrieval time and checksum.</p>
          </Card>
          <Card title="Your access">
            <div className="flex flex-wrap gap-1">{me.permissions.map((p) => <code key={p} className="rounded bg-slate-100 px-1.5 py-0.5 font-mono text-[11px]">{p}</code>)}</div>
            <p className="mt-3 text-xs text-ink-faint">Permissions are enforced by the server on every request. Uploaded files are checked for type and size; no malware scanner is configured.</p>
          </Card>
        </div>
      </div>
    </>
  );
}
