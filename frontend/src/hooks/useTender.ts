import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useNavigate, useParams } from "react-router-dom";

import { api } from "@/api/client";
import type { Tender, TenderDetail, WorkflowRun } from "@/types";

export const useTenders = () => useQuery({ queryKey: ["tenders"], queryFn: () => api.get<Tender[]>("/tenders") });

/**
 * Resolves the tender a workspace page is showing. Without an id in the URL it opens the first visible tender.
 */
export function useSelectedTender(basePath: string) {
  const { tenderId } = useParams();
  const navigate = useNavigate();
  const tenders = useTenders();
  useEffect(() => {
    if (tenderId || !tenders.data?.length) return;
    navigate(`${basePath}/${tenders.data[0].id}`, { replace: true });
  }, [tenderId, tenders.data, basePath, navigate]);

  const detail = useQuery({
    queryKey: ["tender", tenderId], queryFn: () => api.get<TenderDetail>(`/tenders/${tenderId}`), enabled: !!tenderId,
  });
  return {
    tenderId, tender: detail.data, tenders: tenders.data ?? [], isLoading: tenders.isLoading || detail.isLoading,
    error: detail.error ?? tenders.error, select: (id: string) => navigate(`${basePath}/${id}`),
    empty: !tenders.isLoading && !tenders.data?.length,
  };
}

/** Starts a workflow through `path` and remembers its id so the page can show live progress. */
export function useLaunch(invalidate: unknown[][] = []) {
  const queryClient = useQueryClient();
  const [workflowId, setWorkflowId] = useState<string | null>(null);
  const mutation = useMutation({
    mutationFn: (path: string) => api.post<WorkflowRun | { workflow: WorkflowRun }>(path),
    onSuccess: (data) => setWorkflowId("workflow" in data ? data.workflow.id : data.id),
  });
  const refresh = () => {
    for (const queryKey of invalidate) queryClient.invalidateQueries({ queryKey });
    queryClient.invalidateQueries({ queryKey: ["overview"] });
  };
  return { workflowId, setWorkflowId, start: mutation.mutate, pending: mutation.isPending, error: mutation.error, refresh };
}
