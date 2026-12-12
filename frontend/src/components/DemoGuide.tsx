import { useQuery } from "@tanstack/react-query";
import { Check, ChevronDown, ChevronUp, Compass } from "lucide-react";
import { useState } from "react";
import { useLocation, useNavigate } from "react-router-dom";

import { api } from "@/api/client";
import { useAuth, type DemoPersona } from "@/app/session";

export interface DemoState {
  demo: boolean; workspace?: string; role?: string; tender_id?: string; tender_version?: number;
  amendment_status?: string | null; evaluation_status?: string | null;
  evaluation_version?: number | null;
}

export const useDemoGuide = () =>
  useQuery({ queryKey: ["demo-guide"], queryFn: () => api.get<DemoState>("/demo/guide"), refetchInterval: (q) => (q.state.data?.demo ? 8000 : false), staleTime: 4000 });

const ROLES: { persona: DemoPersona; role: string; label: string }[] = [
  { persona: "officer", role: "procurement_officer", label: "Officer" },
  { persona: "supplier", role: "supplier_admin", label: "Supplier" },
  { persona: "evaluator", role: "evaluator", label: "Evaluator" },
];

interface Step { title: string; detail: string; done: boolean; persona: DemoPersona; path: string; action: string }

function steps(s: DemoState): Step[] {
  const t = s.tender_id;
  const amended = s.amendment_status === "approved";
  const proposed = s.amendment_status === "uploaded" || s.amendment_status === "analyzed";
  return [
    { title: "Read the tender", detail: "Click a requirement: the source page opens with the sentence highlighted.",
      done: false, persona: "officer", path: `/app/workbench/${t}`, action: "Workbench" },
    { title: "See a bidder's side", detail: "Compliance decided by rules, an evidence-only draft, and what the Red Team flagged.",
      done: false, persona: "supplier", path: `/app/bid-studio/${t}`, action: "Bid Studio" },
    { title: "Compare the bids", detail: "Three bidders, one frozen rubric: gates, marks and price corrections.",
      done: false, persona: "evaluator", path: `/app/evaluation/${t}`, action: "Evaluation Room" },
    { title: amended ? "Version 2 is in force" : proposed ? "Approve the proposed change" : "Change the tender",
      detail: amended ? "Version 1 is preserved. Only the affected checks were re-run."
        : proposed ? "The agent proposed the change with its citation. Nothing changes until a person approves."
        : "Load the sample amendment: the warranty rises from one year to three.",
      done: amended, persona: "officer", path: `/app/workbench/${t}?tab=amendments`, action: "Amendments" },
    { title: "See what the change did", detail: amended ? "Each bidder sees the status before and after; the evaluation is marked stale."
        : "After the amendment: before-and-after for the bidder, and a stale evaluation.",
      done: false, persona: "supplier", path: `/app/bid-studio/${t}`, action: "Bid Studio" },
    ...(amended ? [{ title: "Run the evaluation again", detail: "On version 2, code re-computes every gate: a bid that led on version 1 can now fail. Takes about two minutes.",
      done: s.evaluation_version != null && s.evaluation_version === s.tender_version, persona: "evaluator" as const, path: `/app/evaluation/${t}`, action: "Evaluation Room" }] : []),
  ];
}

/** A small, collapsible guide shown only inside a private demo workspace. */
export function DemoGuide() {
  const guide = useDemoGuide();
  const { enterDemo } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();
  const [open, setOpen] = useState(() => (sessionStorage.getItem("tenderos.demo-guide") ?? (window.innerWidth < 640 ? "closed" : "open")) !== "closed");
  const [busy, setBusy] = useState(false);
  const state = guide.data;
  if (!state?.demo) return null;

  const toggle = () => { sessionStorage.setItem("tenderos.demo-guide", open ? "closed" : "open"); setOpen(!open); };
  const go = async (persona: DemoPersona, path: string) => {
    const current = ROLES.find((r) => r.role === state.role)?.persona;
    setBusy(true);
    try {
      if (current !== persona) await enterDemo(persona);
      navigate(path);
    } finally {
      setBusy(false);
      if (window.innerWidth < 640) setOpen(false);  // on a phone the guide would cover the page it just opened
    }
  };
  const list = steps(state);
  const persona = ROLES.find((r) => r.role === state.role)?.persona;
  const onAmendments = new URLSearchParams(location.search).get("tab") === "amendments";
  // The step being looked at: same role, same page, and (on the Workbench) the same tab. After the amendment,
  // the bidder's page is the last step rather than the second.
  const matches = list.map((step) => {
    const [path, query] = step.path.split("?");
    return step.persona === persona && location.pathname.startsWith(path) && (query === "tab=amendments") === (onAmendments && path.includes("/workbench/"));
  });
  const amended = state.amendment_status === "approved";
  const currentIndex = amended && matches[5] ? 5 : amended && matches[4] ? 4 : matches.indexOf(true);

  return (
    <aside aria-label="Demo guide" className="fixed bottom-3 right-3 z-30 w-[330px] max-w-[calc(100vw-1.5rem)] overflow-hidden sm:bottom-5 sm:right-5 rounded-xl border border-line bg-white shadow-[0_18px_50px_-12px_rgba(12,31,77,.35)]">
      <button type="button" onClick={toggle} className="flex w-full items-center justify-between gap-2 bg-brand-900 px-4 py-2.5 text-left text-white">
        <span className="flex items-center gap-2 text-[13px] font-semibold"><Compass className="h-4 w-4" />Demo guide</span>
        <span className="flex items-center gap-2 text-[11px] text-brand-100">private workspace {state.workspace}{open ? <ChevronDown className="h-4 w-4" /> : <ChevronUp className="h-4 w-4" />}</span>
      </button>
      {open && (
        <div className="p-3">
          <div className="mb-2 flex items-center gap-1.5">
            <span className="text-[11px] font-semibold uppercase tracking-wider text-ink-faint">View as</span>
            {ROLES.map((r) => (
              <button key={r.persona} type="button" disabled={busy} onClick={() => go(r.persona, list.find((x) => x.persona === r.persona)!.path)}
                className={`rounded-md px-2 py-1 text-[12px] font-medium ring-1 ring-inset transition ${state.role === r.role ? "bg-brand-600 text-white ring-brand-600" : "bg-white text-ink-soft ring-line hover:bg-slate-50"}`}>
                {r.label}
              </button>
            ))}
          </div>
          <ol className="space-y-0.5">
            {list.map((step, index) => {
              const current = index === currentIndex;
              return (
                <li key={step.title} className={`rounded-lg px-2.5 ${current ? "bg-brand-50 py-2" : "py-1"}`}>
                  <div className="flex items-start gap-2.5">
                    <span className={`mt-0.5 grid h-5 w-5 shrink-0 place-items-center rounded-full text-[11px] font-semibold ${step.done ? "bg-emerald-600 text-white" : current ? "bg-brand-600 text-white" : "bg-slate-100 text-ink-soft"}`}>
                      {step.done ? <Check className="h-3 w-3" /> : index + 1}
                    </span>
                    {current ? (
                      <div className="min-w-0">
                        <div className="text-[13px] font-semibold leading-5">{step.title}</div>
                        <div className="text-[12px] leading-4 text-ink-soft">{step.detail}</div>
                      </div>
                    ) : (
                      <button type="button" disabled={busy} onClick={() => go(step.persona, step.path)}
                        className="flex min-w-0 flex-1 items-center justify-between gap-2 text-left text-[13px] leading-5 text-ink hover:text-brand-600 disabled:opacity-50">
                        <span className="truncate font-medium">{step.title}</span>
                        <span className="shrink-0 text-[12px] font-semibold text-brand-600">{step.action} →</span>
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ol>
        </div>
      )}
    </aside>
  );
}
