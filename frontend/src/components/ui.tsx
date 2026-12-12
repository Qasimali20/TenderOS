import clsx from "clsx";
import { AlertTriangle, Loader2, X } from "lucide-react";
import { useEffect, type ButtonHTMLAttributes, type ReactNode } from "react";

import { titleCase } from "@/lib/format";
import type { Provenance } from "@/types";

export type Tone = "green" | "amber" | "red" | "blue" | "slate" | "violet";

const TONES: Record<Tone, string> = {
  green: "bg-emerald-50 text-emerald-800 ring-emerald-600/20",
  amber: "bg-amber-50 text-amber-800 ring-amber-600/25",
  red: "bg-rose-50 text-rose-800 ring-rose-600/20",
  blue: "bg-brand-50 text-brand-700 ring-brand-500/20",
  slate: "bg-slate-100 text-slate-700 ring-slate-500/20",
  violet: "bg-violet-50 text-violet-800 ring-violet-600/20",
};

const STATUS_TONE: Record<string, Tone> = {
  compliant: "green", passes_mandatory_gate: "green", completed: "green", approved: "green", verified_citation: "green",
  supported: "green", yes: "green", ok: "green", success: "green", high_relevance: "green", evaluated: "green",
  scores_approved: "green", report_approved: "green", resolved: "green", live: "green", passed: "green",
  published: "blue", running: "blue", opened: "blue", bids_opened: "blue", analyzed: "blue", submitted_sealed: "blue",
  approved_by_supplier: "blue", pending: "blue", medium: "blue", info: "blue", added: "blue", deterministic: "blue",
  partially_compliant: "amber", requires_verification: "amber", pending_human_verification: "amber",
  waiting_human: "amber", needs_review: "amber", partly: "amber", stale: "amber", modified: "amber", deadline: "amber",
  fixture: "amber", escalated: "amber", uploaded: "amber", draft: "slate", supplier_declared: "slate",
  missing: "red", expired: "red", conflicting: "red", fails_mandatory_gate: "red", failed: "red", rejected: "red",
  critical: "red", high: "red", no: "red", denied: "red", removed: "red", unsupported: "red", open: "amber",
  low: "slate", not_applicable: "slate", superseded: "slate", unchanged: "slate", closed: "slate",
};

export const toneOf = (status: string | null | undefined): Tone => STATUS_TONE[status ?? ""] ?? "slate";

export function Badge({ tone = "slate", children, className }: { tone?: Tone; children: ReactNode; className?: string }) {
  return (
    <span className={clsx("inline-flex items-center gap-1 whitespace-nowrap rounded px-1.5 py-0.5 text-[11px] font-medium ring-1 ring-inset", TONES[tone], className)}>
      {children}
    </span>
  );
}

export const StatusBadge = ({ status, label }: { status: string | null | undefined; label?: string }) =>
  status ? <Badge tone={toneOf(status)}>{label ?? titleCase(status)}</Badge> : null;

const PROVENANCE: Record<Provenance, [string, Tone, string]> = {
  real_public: ["Public notice", "blue", "Read unmodified from the public procurement portal"],
  user_upload: ["Uploaded", "slate", "Uploaded by a user of this organisation"],
};

export function ProvenanceTag({ value }: { value: Provenance | string | null | undefined }) {
  const entry = PROVENANCE[value as Provenance];
  if (!entry) return null;
  return <span title={entry[2]}><Badge tone={entry[1]}>{entry[0]}</Badge></span>;
}

export function InferenceTag({ mode }: { mode: string | null | undefined }) {
  if (!mode) return null;
  const label = mode === "live" ? "Live model" : mode === "fixture" ? "Recorded fixture" : "Deterministic code";
  return <Badge tone={toneOf(mode)}>{label}</Badge>;
}

type ButtonProps = ButtonHTMLAttributes<HTMLButtonElement> & {
  variant?: "primary" | "secondary" | "ghost" | "danger"; loading?: boolean; icon?: ReactNode; size?: "sm" | "md";
};

export function Button({ variant = "secondary", loading, icon, size = "md", className, children, disabled, ...rest }: ButtonProps) {
  return (
    <button
      type="button"
      disabled={disabled || loading}
      className={clsx(
        "inline-flex items-center justify-center gap-1.5 whitespace-nowrap rounded-lg font-semibold transition-colors disabled:cursor-not-allowed disabled:opacity-50",
        size === "sm" ? "h-7 px-2.5 text-xs" : "h-9 px-3.5 text-[13px]",
        variant === "primary" && "bg-brand-500 text-white shadow-sm hover:bg-brand-600",
        variant === "secondary" && "border border-line bg-white text-ink shadow-sm hover:bg-slate-50",
        variant === "ghost" && "text-ink-soft hover:bg-slate-100",
        variant === "danger" && "bg-rose-600 text-white hover:bg-rose-700",
        className,
      )}
      {...rest}
    >
      {loading ? <Loader2 className="h-3.5 w-3.5 animate-spin" /> : icon}
      {children}
    </button>
  );
}

export function Card({ title, action, children, className, flush }: {
  title?: ReactNode; action?: ReactNode; children: ReactNode; className?: string; flush?: boolean;
}) {
  return (
    <section className={clsx("card", className)}>
      {(title || action) && (
        <header className="flex min-h-[52px] flex-wrap items-center justify-between gap-x-3 gap-y-2 border-b border-line px-5 py-2.5">
          <h2 className="min-w-0 truncate">{title}</h2>
          <div className="flex max-w-full flex-wrap items-center gap-2 sm:shrink-0">{action}</div>
        </header>
      )}
      <div className={flush ? "" : "p-5"}>{children}</div>
    </section>
  );
}

export function Stat({ label, value, hint, tone }: { label: string; value: ReactNode; hint?: ReactNode; tone?: Tone }) {
  const bar = { green: "#0e9f6e", amber: "#f2a600", red: "#e11d48", blue: "#257de0", slate: "#94a3b8", violet: "#6a4ce2" }[tone ?? "slate"];
  return (
    <div className="rounded-lg border border-slate-200 bg-white px-5 py-4 shadow-[0_1px_2px_rgba(15,27,45,.04)]" style={{ borderLeft: `4px solid ${bar}` }}>
      <div className="truncate text-[12.5px] font-medium text-slate-500">{label}</div>
      <div className="mt-1 text-[28px] font-semibold leading-8 tracking-[-0.02em] tabular-nums text-slate-900">{value}</div>
      {hint && <div className="mt-1 text-[12px] text-slate-400">{hint}</div>}
    </div>
  );
}

export const Spinner = ({ label = "Loading" }: { label?: string }) => (
  <div className="flex items-center justify-center gap-2 p-8 text-ink-faint"><Loader2 className="h-4 w-4 animate-spin" />{label}</div>
);

export const Empty = ({ title, children }: { title: string; children?: ReactNode }) => (
  <div className="px-6 py-14 text-center">
    <div className="text-[15px] font-semibold text-ink">{title}</div>
    {children && <div className="mx-auto mt-1 max-w-md text-ink-faint">{children}</div>}
  </div>
);

export function ErrorNote({ error }: { error: unknown }) {
  if (!error) return null;
  return (
    <div role="alert" className="flex items-start gap-2 rounded-md border border-rose-200 bg-rose-50 px-3 py-2 text-rose-800">
      <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
      <span>{error instanceof Error ? error.message : String(error)}</span>
    </div>
  );
}

export function Banner({ tone = "amber", children, action }: { tone?: "amber" | "blue" | "red" | "green"; children: ReactNode; action?: ReactNode }) {
  const style = {
    amber: "border-amber-200 bg-amber-50 text-amber-900", blue: "border-brand-100 bg-brand-50 text-brand-900",
    red: "border-rose-200 bg-rose-50 text-rose-900", green: "border-emerald-200 bg-emerald-50 text-emerald-900",
  }[tone];
  return (
    <div className={clsx("flex items-center justify-between gap-3 rounded-lg border px-4 py-2.5", style)}>
      <div className="min-w-0">{children}</div>
      {action}
    </div>
  );
}

export function Tabs<T extends string>({ tabs, value, onChange }: {
  tabs: { key: T; label: string; count?: number }[]; value: T; onChange: (key: T) => void;
}) {
  return (
    <div role="tablist" className="flex gap-1 overflow-x-auto border-b border-line [scrollbar-width:none]">
      {tabs.map((t) => (
        <button
          key={t.key} role="tab" type="button" aria-selected={value === t.key} onClick={() => onChange(t.key)}
          className={clsx("-mb-px shrink-0 whitespace-nowrap border-b-2 px-3 py-2.5 text-[13.5px] font-medium transition-colors",
            value === t.key ? "border-brand-500 text-brand-600" : "border-transparent text-ink-faint hover:text-ink")}
        >
          {t.label}
          {t.count != null && <span className="ml-1.5 rounded bg-slate-100 px-1.5 py-0.5 text-[11px] text-ink-soft">{t.count}</span>}
        </button>
      ))}
    </div>
  );
}

export function Modal({ title, onClose, children, wide }: { title: ReactNode; onClose: () => void; children: ReactNode; wide?: boolean }) {
  useEffect(() => {
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && onClose();
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [onClose]);
  return (
    <div className="fixed inset-0 z-50 flex items-start justify-center overflow-y-auto bg-ink/40 p-6" onMouseDown={onClose}>
      <div role="dialog" aria-modal="true" onMouseDown={(e) => e.stopPropagation()}
        className={clsx("card w-full shadow-xl", wide ? "max-w-5xl" : "max-w-xl")}>
        <header className="flex items-center justify-between border-b border-line px-4 py-2.5">
          <h2 className="truncate">{title}</h2>
          <button type="button" aria-label="Close" onClick={onClose} className="rounded p-1 text-ink-faint hover:bg-slate-100"><X className="h-4 w-4" /></button>
        </header>
        <div className="p-4">{children}</div>
      </div>
    </div>
  );
}

export function PageHeader({ title, subtitle, actions }: { title: ReactNode; subtitle?: ReactNode; actions?: ReactNode }) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-4">
      <div className="min-w-0">
        <h1>{title}</h1>
        {subtitle && <div className="mt-1 max-w-3xl text-[14.5px] text-ink-soft">{subtitle}</div>}
      </div>
      <div className="flex flex-wrap items-center gap-2">{actions}</div>
    </div>
  );
}

/** Compact key/value rendering for rule and metadata objects. */
export function KeyValues({ data }: { data: Record<string, unknown> | null | undefined }) {
  const entries = Object.entries(data ?? {}).filter(([, v]) => v != null && v !== "" && !(Array.isArray(v) && !v.length));
  if (!entries.length) return <span className="text-ink-faint">None</span>;
  return (
    <dl className="grid grid-cols-[auto_1fr] gap-x-3 gap-y-1 text-xs">
      {entries.map(([k, v]) => (
        <div key={k} className="contents">
          <dt className="text-ink-faint">{titleCase(k)}</dt>
          <dd className="min-w-0 break-words font-mono text-[11.5px] text-ink">
            {typeof v === "object" ? JSON.stringify(v) : String(v)}
          </dd>
        </div>
      ))}
    </dl>
  );
}
