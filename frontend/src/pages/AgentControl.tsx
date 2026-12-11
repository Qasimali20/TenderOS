import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import clsx from "clsx";
import { ChevronRight, RotateCcw } from "lucide-react";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { api } from "@/api/client";
import { Badge, Button, Card, Empty, ErrorNote, InferenceTag, KeyValues, PageHeader, Spinner, StatusBadge } from "@/components/ui";
import { Bars, Dial, Kpi, KpiStrip, PALETTE, Ring, Tile } from "@/components/bi";
import { WeekColumns } from "@/components/WeekColumns";
import { latestTasks, StepIcon, useWorkflow } from "@/components/WorkflowLive";
import { dateTime, duration, titleCase } from "@/lib/format";
import type { AgentTask, WorkflowRun } from "@/types";

const KIND_LABEL: Record<string, string> = { agent: "Model-backed agent", deterministic: "Deterministic code", human_gate: "Human approval gate" };

function TaskCard({ task }: { task: AgentTask }) {
  const [open, setOpen] = useState(false);
  const hasOutput = Object.keys(task.output ?? {}).length > 0;
  return (
    <li className="card p-3">
      <div className="flex flex-wrap items-start justify-between gap-2">
        <div className="flex min-w-0 items-start gap-2.5">
          <StepIcon status={task.status} kind={task.kind} />
          <div className="min-w-0">
            <div className="font-semibold">{task.agent_name}</div>
            <div className="text-xs text-ink-faint">{titleCase(task.node)} · {KIND_LABEL[task.kind] ?? task.kind}</div>
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-1.5">
          <InferenceTag mode={task.inference_mode} />
          {task.retries > 0 && <Badge tone="amber">{task.retries} retr{task.retries === 1 ? "y" : "ies"}</Badge>}
          <StatusBadge status={task.status} />
        </div>
      </div>
      {task.summary && <p className="mt-2">{task.summary}</p>}
      {task.error && <p className="mt-2 rounded bg-rose-50 px-2 py-1 text-rose-800">{task.error}</p>}
      <dl className="mt-2 flex flex-wrap gap-x-5 gap-y-1 text-xs text-ink-soft">
        <div><dt className="inline text-ink-faint">Started </dt><dd className="inline">{dateTime(task.started_at)}</dd></div>
        <div><dt className="inline text-ink-faint">Duration </dt><dd className="inline tabular-nums">{duration(task.latency_ms)}</dd></div>
        {task.model && <div><dt className="inline text-ink-faint">Model </dt><dd className="inline font-mono">{task.model}</dd></div>}
        {task.prompt_version && <div><dt className="inline text-ink-faint">Prompt </dt><dd className="inline font-mono">{task.prompt_version}</dd></div>}
        {task.llm_calls > 0 && <div><dt className="inline text-ink-faint">Model calls </dt><dd className="inline tabular-nums">{task.llm_calls}</dd></div>}
      </dl>
      {!!task.tool_activity?.length && (
        <div className="mt-2">
          <div className="label mb-1">Tool activity</div>
          <ul className="space-y-0.5 text-xs">
            {task.tool_activity.slice(0, open ? undefined : 4).map((tool, i) => (
              <li key={i} className="flex gap-2"><span className="shrink-0 font-mono text-brand-600">{String(tool.tool)}</span><span className="min-w-0 text-ink-soft">{String(tool.detail ?? "")}</span></li>
            ))}
            {!open && task.tool_activity.length > 4 && <li className="text-ink-faint">and {task.tool_activity.length - 4} more</li>}
          </ul>
        </div>
      )}
      {(hasOutput || task.tool_activity?.length > 4) && (
        <button type="button" onClick={() => setOpen((v) => !v)} className="mt-2 inline-flex items-center gap-1 text-xs font-medium text-brand-600">
          <ChevronRight className={clsx("h-3.5 w-3.5 transition-transform", open && "rotate-90")} />{open ? "Hide" : "Show"} structured output
        </button>
      )}
      {open && hasOutput && <div className="mt-2 rounded bg-slate-50 p-2"><KeyValues data={task.output} /></div>}
    </li>
  );
}

function RunDetail({ workflowId }: { workflowId: string }) {
  const queryClient = useQueryClient();
  const { data: run, isLoading, error, active } = useWorkflow(workflowId);
  const resume = useMutation({
    mutationFn: () => api.post(`/workflows/${workflowId}/resume`),
    onSuccess: () => { queryClient.invalidateQueries({ queryKey: ["workflow", workflowId] }); queryClient.invalidateQueries({ queryKey: ["workflows"] }); },
  });
  if (isLoading) return <Spinner />;
  if (!run) return <ErrorNote error={error} />;
  const tasks = latestTasks(run);
  const total = run.tasks.reduce((sum, t) => sum + (t.latency_ms ?? 0), 0);

  return (
    <div className="space-y-3">
      <Card>
        <div className="flex flex-wrap items-start justify-between gap-3">
          <div className="min-w-0">
            <div className="flex items-center gap-2">
              {active && <span className="pulse-dot h-2 w-2 rounded-full bg-brand-500" />}
              <h2 className="truncate">{run.title}</h2>
            </div>
            <div className="mt-0.5 text-xs text-ink-faint">
              {titleCase(run.workflow_type)} · started {dateTime(run.started_at)}{run.completed_at && ` · ended ${dateTime(run.completed_at)}`} · {duration(total)} of agent time
            </div>
          </div>
          <div className="flex items-center gap-2">
            <StatusBadge status={run.status} label={run.status === "waiting_human" ? "Waiting for human approval" : undefined} />
            {run.status === "failed" && <Button size="sm" icon={<RotateCcw className="h-3.5 w-3.5" />} loading={resume.isPending} onClick={() => resume.mutate()}>Resume from checkpoint</Button>}
          </div>
        </div>
        <ol className="mt-4 flex flex-wrap items-stretch gap-y-2">
          {run.graph.map((step, i) => {
            const task = tasks.get(step.node);
            return (
              <li key={step.node} className="flex items-center">
                <div className={clsx("flex h-full w-56 items-start gap-2 rounded-md border px-2.5 py-2",
                  task?.status === "running" ? "border-brand-500 bg-brand-50" : "border-line bg-white")}>
                  <StepIcon status={task?.status} kind={step.kind} />
                  <div className="min-w-0">
                    <div className="text-xs font-semibold leading-4">{step.agent}</div>
                    <div className="truncate text-[11px] text-ink-faint">{titleCase(step.node)}</div>
                    <div className="text-[11px] tabular-nums text-ink-faint">{task ? duration(task.latency_ms) : "Not started"}</div>
                  </div>
                </div>
                {i < run.graph.length - 1 && <ChevronRight className="mx-0.5 h-4 w-4 shrink-0 text-ink-faint" />}
              </li>
            );
          })}
        </ol>
        {run.error && <div className="mt-3"><ErrorNote error={run.error} /></div>}
        {run.result && Object.keys(run.result).length > 0 && (
          <div className="mt-3 rounded bg-slate-50 p-2.5"><div className="label mb-1">Run result</div><KeyValues data={run.result} /></div>
        )}
      </Card>
      <ul className="space-y-2">{run.tasks.map((task) => <TaskCard key={task.id} task={task} />)}</ul>
      <p className="text-xs text-ink-faint">Tasks show summaries, evidence references and validation results. Model reasoning text is never stored or displayed.</p>
    </div>
  );
}

interface AgentStats {
  totals: { runs: number; tasks: number; model_calls: number; success_rate: number | null; median_run_seconds: number | null; waiting_human: number };
  by_agent: { agent: string; tasks: number; model_calls: number; avg_seconds: number; failed: number }[];
  by_workflow: { name: string; count: number }[]; by_mode: Record<string, number>;
  runs_by_day: { day: string; completed: number; failed: number }[];
}

function Operations() {
  const { data } = useQuery({ queryKey: ["analytics", "agents"], queryFn: () => api.get<AgentStats>("/analytics/agents"), refetchInterval: 15_000 });
  if (!data || !data.totals.runs) return null;
  const t = data.totals;
  const modes = Object.entries(data.by_mode).map(([key, count]) => ({ name: key, count, label: key === "live" ? "Model" : key === "deterministic" ? "Code" : "Recorded", color: key === "live" ? PALETTE[6] : key === "deterministic" ? PALETTE[0] : PALETTE[3] }));
  return (
    <div className="mb-4 space-y-4">
      <KpiStrip>
        <Kpi color={PALETTE[0]} label="Workflow runs" value={t.runs} sub={`${t.tasks} agent tasks`} />
        <Kpi color={PALETTE[6]} label="Model calls" value={t.model_calls.toLocaleString("en-US")} />
        <Kpi color={PALETTE[2]} label="Runs without failure" value={t.success_rate == null ? "-" : `${t.success_rate}%`} />
        <Kpi color={PALETTE[3]} label="Median run time" value={t.median_run_seconds == null ? "-" : duration(t.median_run_seconds * 1000)} />
        <Kpi color={PALETTE[1]} label="Waiting for a person" value={t.waiting_human} sub="Stopped at a human gate" />
        <Kpi color={PALETTE[7]} label="Failed tasks" value={data.by_agent.reduce((sum, a) => sum + a.failed, 0)} />
      </KpiStrip>
      <div className="grid gap-4 xl:grid-cols-12">
        <Tile title="Runs per day" note="last 14 days · red = failed" className="xl:col-span-6">
          <WeekColumns height={220} unit="Completed" data={data.runs_by_day.map((d) => ({ name: d.day, count: d.completed, other: d.failed }))} stackedKey={{ label: "Failed", color: PALETTE[7] }} />
        </Tile>
        <Tile title="Work by agent" note="tasks, with average duration" className="xl:col-span-3">
          <Bars items={data.by_agent.map((a) => ({ name: a.agent, label: a.agent.replace(" Agent", ""), count: a.tasks, hint: `${a.avg_seconds}s` }))} limit={8} />
        </Tile>
        <Tile title="How the work was done" note="agent tasks" className="xl:col-span-3">
          <Ring centerLabel="Tasks" size={124} items={modes} />
          <div className="mt-4 border-t border-slate-100 pt-4"><Dial value={t.success_rate} label="Runs without failure" /></div>
        </Tile>
      </div>
    </div>
  );
}

export default function AgentControl() {
  const { workflowId } = useParams();
  const navigate = useNavigate();
  const runs = useQuery({ queryKey: ["workflows"], queryFn: () => api.get<WorkflowRun[]>("/workflows?limit=60"), refetchInterval: 5_000 });

  useEffect(() => {
    if (!workflowId && runs.data?.length) navigate(`/app/agents/${runs.data[0].id}`, { replace: true });
  }, [workflowId, runs.data, navigate]);

  return (
    <>
      <PageHeader title="Agent Control Center" />
      <Operations />
      <div className="grid gap-4 xl:grid-cols-[320px_minmax(0,1fr)]">
        <Card title="Workflow runs" flush className="self-start">
          {runs.isLoading ? <Spinner /> : runs.data?.length ? (
            <ul className="max-h-[calc(100vh-220px)] divide-y divide-line overflow-y-auto scroll-thin">
              {runs.data.map((run) => (
                <li key={run.id}>
                  <button type="button" onClick={() => navigate(`/app/agents/${run.id}`)}
                    className={clsx("block w-full px-3 py-2 text-left hover:bg-slate-50", run.id === workflowId && "bg-brand-50")}>
                    <div className="flex items-center justify-between gap-2">
                      <span className="truncate font-medium">{titleCase(run.workflow_type)}</span>
                      <StatusBadge status={run.status} />
                    </div>
                    <div className="truncate text-xs text-ink-faint">{run.title}</div>
                    <div className="text-[11px] text-ink-faint">{dateTime(run.started_at)}</div>
                  </button>
                </li>
              ))}
            </ul>
          ) : <Empty title="No workflow runs yet" />}
        </Card>
        {workflowId ? <RunDetail key={workflowId} workflowId={workflowId} /> : <Card><Empty title="Select a workflow run" /></Card>}
      </div>
    </>
  );
}
