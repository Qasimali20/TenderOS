import { useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { Bot, Check, Cog, Loader2, UserCheck, X } from "lucide-react";
import { useEffect, useRef } from "react";
import { Link } from "react-router-dom";

import { api } from "@/api/client";
import { InferenceTag, StatusBadge } from "@/components/ui";
import { duration, titleCase } from "@/lib/format";
import type { AgentTask, WorkflowDetail } from "@/types";

const TERMINAL = new Set(["completed", "failed", "waiting_human", "escalated"]);
const KIND_ICON = { agent: Bot, deterministic: Cog, human_gate: UserCheck } as const;

/**
 * Keeps a run's cached detail fresh from its server-sent events while it is in flight, and calls `onDone`
 * once when the run is first seen in a terminal state. Completion is detected from the run's status rather
 * than from the stream's closing event, because the stream is torn down as soon as the status turns terminal.
 */
export function useWorkflow(workflowId: string | null | undefined, onDone?: (status: string) => void) {
  const queryClient = useQueryClient();
  const done = useRef(onDone);
  done.current = onDone;
  const notified = useRef<string | null>(null);
  const query = useQuery({
    queryKey: ["workflow", workflowId], queryFn: () => api.get<WorkflowDetail>(`/workflows/${workflowId}`),
    enabled: !!workflowId, staleTime: 0,
    // A safety net if the event stream drops: poll slowly while the run is in flight.
    refetchInterval: (q) => (q.state.data && !TERMINAL.has(q.state.data.status) ? 5_000 : false),
  });
  const status = query.data?.id === workflowId ? query.data?.status : undefined;
  const active = !!status && !TERMINAL.has(status);

  useEffect(() => {
    if (!workflowId || !active) return;
    const source = new EventSource(api.streamUrl(workflowId));
    const refresh = () => queryClient.invalidateQueries({ queryKey: ["workflow", workflowId] });
    for (const type of ["task_started", "task_finished", "run_started", "run_finished", "end"]) source.addEventListener(type, refresh);
    return () => source.close();
  }, [workflowId, active, queryClient]);

  useEffect(() => {
    if (!workflowId || !status || !TERMINAL.has(status) || notified.current === workflowId) return;
    notified.current = workflowId;
    queryClient.invalidateQueries({ queryKey: ["workflows"] });
    done.current?.(status);
  }, [workflowId, status, queryClient]);

  return { ...query, active };
}

export function StepIcon({ status, kind }: { status: string | undefined; kind: string }) {
  const Icon = KIND_ICON[kind as keyof typeof KIND_ICON] ?? Cog;
  const base = "grid h-7 w-7 shrink-0 place-items-center rounded-full ring-1 ring-inset";
  if (status === "running") return <span className={clsx(base, "bg-brand-50 text-brand-600 ring-brand-500/40")}><Loader2 className="h-3.5 w-3.5 animate-spin" /></span>;
  if (status === "failed") return <span className={clsx(base, "bg-rose-50 text-rose-700 ring-rose-600/30")}><X className="h-3.5 w-3.5" /></span>;
  if (status === "waiting_human" || status === "escalated") return <span className={clsx(base, "bg-amber-50 text-amber-700 ring-amber-600/30")}><UserCheck className="h-3.5 w-3.5" /></span>;
  if (status === "completed") return <span className={clsx(base, "bg-emerald-50 text-emerald-700 ring-emerald-600/30")}><Check className="h-3.5 w-3.5" /></span>;
  return <span className={clsx(base, "bg-slate-50 text-ink-faint ring-slate-300")}><Icon className="h-3.5 w-3.5" /></span>;
}

/** The latest task recorded for each node of the run's graph. */
export function latestTasks(run: WorkflowDetail): Map<string, AgentTask> {
  const map = new Map<string, AgentTask>();
  for (const task of run.tasks) map.set(task.node, task);
  return map;
}

/** Compact live progress for a workflow that was just started from a page. */
export function WorkflowLive({ workflowId, onDone }: { workflowId: string | null | undefined; onDone?: (status: string) => void }) {
  const { data: run, active } = useWorkflow(workflowId, onDone);
  if (!workflowId || !run) return null;
  const tasks = latestTasks(run);
  return (
    <div className={clsx("card overflow-hidden", active && "ring-1 ring-brand-500/40")}>
      <div className="flex items-center justify-between gap-3 border-b border-line bg-slate-50 px-3 py-2">
        <div className="flex min-w-0 items-center gap-2">
          {active && <span className="pulse-dot h-2 w-2 rounded-full bg-brand-500" />}
          <span className="truncate font-medium">{run.title}</span>
          <StatusBadge status={run.status} label={run.status === "waiting_human" ? "Waiting for human approval" : undefined} />
        </div>
        <Link to={`/app/agents/${run.id}`} className="shrink-0 text-xs font-medium text-brand-600 hover:underline">Open in Agent Control Center</Link>
      </div>
      <ol className="divide-y divide-line">
        {run.graph.map((step) => {
          const task = tasks.get(step.node);
          return (
            <li key={step.node} className="flex items-start gap-3 px-3 py-2">
              <StepIcon status={task?.status} kind={step.kind} />
              <div className="min-w-0 flex-1">
                <div className="flex flex-wrap items-center gap-x-2 gap-y-0.5">
                  <span className="font-medium">{step.agent}</span>
                  <span className="text-xs text-ink-faint">{titleCase(step.node)}</span>
                  {task && task.status !== "running" && <InferenceTag mode={task.inference_mode} />}
                </div>
                {task?.summary && <div className="text-ink-soft">{task.summary}</div>}
                {task?.error && <div className="text-rose-700">{task.error}</div>}
              </div>
              <span className="shrink-0 text-xs tabular-nums text-ink-faint">{task?.latency_ms != null ? duration(task.latency_ms) : ""}</span>
            </li>
          );
        })}
      </ol>
      {run.error && <div className="border-t border-line bg-rose-50 px-3 py-2 text-rose-800">{run.error}</div>}
    </div>
  );
}
