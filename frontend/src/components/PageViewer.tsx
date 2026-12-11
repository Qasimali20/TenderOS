import { ChevronLeft, ChevronRight, Download, FileWarning } from "lucide-react";
import { useEffect, useState } from "react";

import { api, auth } from "@/api/client";
import { Button, Modal } from "@/components/ui";
import type { DocumentMeta, EvidenceRef } from "@/types";

export interface PageTarget { documentId: string; page: number; highlight?: string; title?: string }

/** A rendered document page with the cited excerpt highlighted by the server. */
export function PageViewer({ target, documents, onNavigate, className }: {
  target: PageTarget | null; documents?: DocumentMeta[]; onNavigate?: (target: PageTarget) => void; className?: string;
}) {
  const [failed, setFailed] = useState(false);
  const [loading, setLoading] = useState(true);
  const src = target ? api.pageImage(target.documentId, target.page, target.highlight) : null;
  useEffect(() => { setFailed(false); setLoading(true); }, [src]);

  if (!target) return <div className="grid h-full place-items-center p-6 text-ink-faint">Select a requirement to see its source page.</div>;
  const doc = documents?.find((d) => d.id === target.documentId);
  const pages = doc?.page_count ?? 0;
  const go = (page: number) => onNavigate?.({ documentId: target.documentId, page });

  return (
    <div className={className ?? "flex h-full flex-col"}>
      <div className="flex items-center justify-between gap-2 border-b border-line px-3 py-1.5">
        {documents && documents.length > 1 && onNavigate ? (
          <select aria-label="Document" className="input h-7 max-w-[60%] text-xs" value={target.documentId}
            onChange={(e) => onNavigate({ documentId: e.target.value, page: 1 })}>
            {documents.map((d) => <option key={d.id} value={d.id}>{d.filename}</option>)}
          </select>
        ) : <span className="truncate text-xs text-ink-soft">{doc?.filename ?? target.title ?? "Source document"}</span>}
        <div className="flex shrink-0 items-center gap-1 text-xs text-ink-soft">
          {onNavigate && (
            <button type="button" aria-label="Previous page" disabled={target.page <= 1} onClick={() => go(target.page - 1)}
              className="rounded p-1 hover:bg-slate-100 disabled:opacity-30"><ChevronLeft className="h-4 w-4" /></button>
          )}
          <span className="tabular-nums">Page {target.page}{pages ? ` of ${pages}` : ""}</span>
          {onNavigate && (
            <button type="button" aria-label="Next page" disabled={!!pages && target.page >= pages} onClick={() => go(target.page + 1)}
              className="rounded p-1 hover:bg-slate-100 disabled:opacity-30"><ChevronRight className="h-4 w-4" /></button>
          )}
          <a aria-label="Download original" title="Download original file" className="rounded p-1 hover:bg-slate-100"
            href={`/api/documents/${target.documentId}/download?access_token=${encodeURIComponent(auth.token ?? "")}`}>
            <Download className="h-4 w-4" />
          </a>
        </div>
      </div>
      <div className="min-h-0 flex-1 overflow-auto bg-slate-100 p-3 scroll-thin">
        {failed ? (
          <div className="grid h-full place-items-center text-center text-ink-faint">
            <div><FileWarning className="mx-auto mb-2 h-6 w-6" />No page preview is available for this document.</div>
          </div>
        ) : (
          <img key={src} src={src!} alt={`Page ${target.page}`} onLoad={() => setLoading(false)} onError={() => setFailed(true)}
            className={`mx-auto w-full max-w-3xl rounded bg-white shadow-card transition-opacity ${loading ? "min-h-[400px] opacity-40" : "opacity-100"}`} />
        )}
      </div>
    </div>
  );
}

/** Clickable citation chips that open the cited page in a dialog. */
export function EvidenceRefs({ refs }: { refs: EvidenceRef[] | null | undefined }) {
  const [open, setOpen] = useState<PageTarget | null>(null);
  if (!refs?.length) return <span className="text-ink-faint">No evidence cited</span>;
  return (
    <>
      <div className="flex flex-wrap gap-1">
        {refs.map((ref, i) => (
          <button key={`${ref.document_id}-${ref.page}-${i}`} type="button" title={ref.excerpt}
            onClick={() => setOpen({ documentId: ref.document_id, page: ref.page, highlight: ref.excerpt, title: ref.title })}
            className="max-w-[240px] truncate rounded border border-line bg-white px-1.5 py-0.5 text-[11px] text-brand-600 hover:border-brand-500">
            {ref.title ?? "Document"} · p.{ref.page}
          </button>
        ))}
      </div>
      {open && (
        <Modal wide title={`${open.title ?? "Evidence"} · page ${open.page}`} onClose={() => setOpen(null)}>
          {open.highlight && <blockquote className="mb-3 border-l-2 border-brand-500 bg-brand-50 px-3 py-2 text-[13px]">{open.highlight}</blockquote>}
          <div className="h-[70vh] overflow-hidden rounded border border-line">
            <PageViewer target={open} onNavigate={setOpen} />
          </div>
        </Modal>
      )}
    </>
  );
}

export const SourceButton = ({ onClick, page }: { onClick: () => void; page: number | null }) =>
  page ? <Button size="sm" variant="ghost" onClick={onClick}>p.{page}</Button> : null;
