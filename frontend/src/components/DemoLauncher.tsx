import { useQuery } from "@tanstack/react-query";
import { ArrowRight, ClipboardCheck, FileSearch, Scale } from "lucide-react";
import { useState, type ReactNode } from "react";
import { useNavigate } from "react-router-dom";

import { api } from "@/api/client";
import { useAuth, type DemoPersona } from "@/app/session";
import { ErrorNote, Modal, Spinner } from "@/components/ui";

interface DemoInfo { available: boolean; personas: { key: DemoPersona; label: string; what: string }[] }

const ICONS: Record<string, ReactNode> = {
  officer: <FileSearch className="h-5 w-5" />, evaluator: <Scale className="h-5 w-5" />, supplier: <ClipboardCheck className="h-5 w-5" />,
};

export const useDemoInfo = () =>
  useQuery({ queryKey: ["demo-info"], queryFn: () => api.get<DemoInfo>("/demo"), staleTime: 5 * 60_000, retry: false });

/** Role picker for the one-click demo. Each visitor gets a private copy of the sample scenario. */
export function DemoLauncher({ onClose }: { onClose: () => void }) {
  const info = useDemoInfo();
  const { enterDemo } = useAuth();
  const navigate = useNavigate();
  const [entering, setEntering] = useState<DemoPersona | null>(null);
  const [error, setError] = useState<unknown>(null);

  const enter = async (persona: DemoPersona) => {
    setEntering(persona);
    setError(null);
    try {
      navigate(await enterDemo(persona));
    } catch (problem) {
      setError(problem);
      setEntering(null);
    }
  };

  return (
    <Modal title="Try the demo" onClose={onClose} wide>
      <p className="mb-4 max-w-2xl text-ink-soft">
        You get your own private copy of a sample tender, built from a real 91-page public bidding document, with three
        sample bidders. Approve, amend and re-evaluate freely: nothing you do affects anyone else. Pick where to start;
        you can switch role at any time.
      </p>
      {info.isLoading ? <Spinner /> : (
        <div className="grid gap-3 md:grid-cols-3">
          {(info.data?.personas ?? []).map((p) => (
            <button key={p.key} type="button" disabled={entering !== null} onClick={() => enter(p.key)}
              className="group flex flex-col rounded-lg border border-line bg-white p-4 text-left transition hover:border-brand-500 hover:shadow-card disabled:opacity-60">
              <span className="mb-3 grid h-10 w-10 place-items-center rounded-md bg-brand-50 text-brand-600">{ICONS[p.key]}</span>
              <span className="text-[15px] font-semibold">{p.label}</span>
              <span className="mt-1 flex-1 text-[13px] leading-5 text-ink-soft">{p.what}</span>
              <span className="mt-3 inline-flex items-center gap-1 text-[13px] font-semibold text-brand-600">
                {entering === p.key ? "Preparing your workspace…" : <>Start here<ArrowRight className="h-3.5 w-3.5 transition group-hover:translate-x-0.5" /></>}
              </span>
            </button>
          ))}
        </div>
      )}
      <div className="mt-3"><ErrorNote error={error} /></div>
      <p className="mt-3 text-xs text-ink-faint">Sample organisations and their documents are invented for this walkthrough. The bidding document is real and public.</p>
    </Modal>
  );
}
