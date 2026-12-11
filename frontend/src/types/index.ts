export type OrgType = "authority" | "supplier" | "platform";
export type Provenance = "real_public" | "user_upload";

export interface Me {
  user_id: string; name: string; email: string; role: string; organization_id: string;
  organization_name: string; organization_type: OrgType; organization_verified: boolean; permissions: string[];
}
export interface TeamMember { id: string; name: string; email: string; role: string; status: string; last_login_at: string | null; created_at: string }
export interface Profile { organization_id: string; legal_name: string; summary: string; categories: string[]; capabilities: string[]; locations: string[]; registrations: Record<string, string> }
export interface SourceState {
  running: boolean; started_at: string | null; finished_at: string | null; checked: number; added: number; errors: string[];
  sources: { key: string; name: string; tenders: number; added?: number; error?: string | null; checked_at?: string }[];
}

export interface Tender {
  id: string; reference_number: string; title: string; buyer_name: string; category: string; location: string;
  procedure: string; status: string; published_date: string | null; deadline: string | null;
  estimated_value: number | null; bid_security: number | null; description: string; current_version: number;
  provenance: Provenance; source_name: string | null; source_url: string | null; source_ref: string | null;
  retrieved_at: string | null; extraction_warnings: string[]; bids_opened_at: string | null;
}
export interface TenderVersion {
  id: string; version_number: number; status: string; deadline: string | null; change_summary: string;
  amendment_id: string | null; approved_at: string | null; source_document_ids: string[];
}
export interface DocumentMeta {
  id: string; filename: string; mime_type: string; size_bytes: number; classification: string; provenance: Provenance;
  source_url: string | null; retrieved_at: string | null; page_count: number; processing_status: string;
  processing_note: string | null; sha256: string;
}
export interface TenderDetail extends Tender {
  versions: TenderVersion[]; documents: DocumentMeta[]; is_owner: boolean; public_source: boolean; rubric_status: string | null;
  requirement_counts: { total: number; mandatory: number; approved: number; needs_review: number };
  pending_approvals?: { id: string; gate: string }[]; bid_counts?: Record<string, number>;
}
export interface Requirement {
  id: string; req_key: string; description: string; source_excerpt: string; requirement_type: string;
  mandatory: boolean; rule: Record<string, unknown>; specification: string | null;
  source_document_id: string | null; page_number: number | null; section: string | null;
  extraction_status: string; review_note: string | null; approved: boolean; change_type: string;
}
export interface Band { label: string; marks: number; op: string; value: number }
export interface Criterion {
  id: string; crit_key: string; name: string; description: string; weight: number; bands: Band[];
  fact_key: string | null; mandatory_gate: boolean; requirement_keys: string[];
  source_document_id: string | null; page_number: number | null; source_excerpt: string;
}
export interface Rubric {
  id: string; version: number; status: string; selection_method: string; technical_total: number;
  pass_mark: number | null; financial_formula: Record<string, string>; source_note: string;
  criteria: Criterion[]; problems: string[];
}
export interface EvidenceRef { evidence_id?: string; document_id: string; page: number; title?: string; excerpt?: string }
export interface Check { name: string; passed: boolean; detail: string; evidence_id: string }
export interface Mapping {
  id: string; req_key: string; tender_version_number: number; status: string; rationale: string; checks: Check[];
  evidence_refs: EvidenceRef[]; missing_information: string[]; next_action: string; review_required: boolean;
  is_current: boolean; superseded_reason: string | null; inference_mode: string;
}
export interface Evidence {
  id: string; document_id: string; evidence_type: string; title: string; issuer: string | null;
  issued_to: string | null; issue_date: string | null; expiry_date: string | null; verification_status: string;
  attributes: Record<string, unknown>; page: number;
}
export interface Finding {
  id: string; severity: string; category: string; scope: string; bid_id: string | null; req_key: string | null;
  description: string; evidence_refs: EvidenceRef[]; recommended_action: string; detector: string; status: string;
}
export interface Readiness {
  mandatory_total: number; mandatory_verified: number; mandatory_missing: number; mandatory_expired: number;
  mandatory_conflicting: number; mandatory_partial: number; needing_human_review: number;
  evidence_coverage: { covered: number; total: number }; open_critical_findings: number;
  status_counts: Record<string, number>; gate_result: string; gate_detail: { failed: string[]; pending: string[] };
  checklist?: { req_key: string; status: string; requirement: string; action: string; mandatory: boolean }[];
  unsupported_statements?: number;
}
export interface Transition { req_key: string; before: string; after: string; rationale: string; previous_rationale: string }
export interface Compliance {
  tender_version: number; current_version: number; requirements: Requirement[]; mappings: Mapping[];
  readiness: Readiness | null; transitions: Transition[]; evidence: Evidence[];
}
export interface Paragraph { text: string; evidence_ids: string[]; support: string; reason: string }
export interface DraftSection { key: string; title: string; paragraphs: Paragraph[] }
export interface PriceLine { item: string; quantity: number; unit_price: number; total_price: number; computed_total?: number; matches?: boolean }
export interface PriceCheck {
  rows: PriceLine[]; corrections: { item: string; rule: string; quoted_total: number; corrected_total: number; difference: number }[];
  evaluated_total: number; quoted_total: number | null;
}
export interface Bid {
  id: string; tender_id: string; status: string; tender_version_number: number;
  price_schedule: PriceLine[]; declared_total: number | null; draft_sections: DraftSection[]; questions: string[];
  readiness: Readiness; stale_reason: string | null; findings: Finding[]; price_check: PriceCheck;
  approved_at: string | null; submitted_at: string | null;
}
export interface BidSummary {
  id: string; status: string; tender_id: string; tender_title: string; reference_number: string;
  tender_version_number: number; current_version: number; stale_reason: string | null;
}
export interface OpportunityMatch {
  relevance: string; relevance_score: number; reasons_for: string[]; reasons_against: string[];
  preparation_complexity: string; inference_mode: string;
  eligibility_screening: { status: string; note: string; mandatory_checked?: number; without_evidence?: { req_key: string; description: string }[] };
}
export interface Opportunity extends Tender { match: OpportunityMatch | null }

export interface WorkflowRun {
  id: string; workflow_type: string; title: string; object_type: string; object_id: string; status: string;
  result: Record<string, unknown>; error: string | null; started_at: string; completed_at: string | null;
}
export interface AgentTask {
  id: string; agent_name: string; node: string; kind: string; status: string; summary: string;
  output: Record<string, unknown>; tool_activity: Record<string, unknown>[]; model: string | null;
  prompt_version: string | null; inference_mode: string; llm_calls: number; retries: number;
  latency_ms: number | null; error: string | null; started_at: string; completed_at: string | null;
}
export interface WorkflowDetail extends WorkflowRun { graph: { node: string; agent: string; kind: string }[]; tasks: AgentTask[] }

export interface EvalBid {
  bid_id: string; supplier_name: string; tender_version_number: number; computed_gate: string;
  gate_result: string; gate_detail: { failed: string[]; pending: string[] };
  gate_decision: { decision: string; by_name: string; note: string } | null; technical_total: number;
  complete: boolean; non_responsive: boolean; quoted_total: number | null; evaluated_total: number;
  price_corrections: PriceCheck["corrections"]; open_findings: number; qualified: boolean; reasons: string[]; rank: number | null;
}
export interface Assessment {
  id: string; bid_id: string; criterion_id: string; crit_key: string; proposed_score: number | null;
  approved_score: number | null; band_label: string | null; fact_value: Record<string, unknown>; rationale: string;
  evidence_refs: EvidenceRef[]; uncertainty: string | null; evaluator_note: string | null; status: string;
}
export interface Evaluation {
  id: string; status: string; stale_reason: string | null; tender_version_number: number; current_tender_version: number;
  rubric_id: string; workflow_run_id: string | null; decision_note: string | null;
  results: {
    bids: EvalBid[]; selection_method: string; pass_mark: number | null; technical_total: number;
    recommendation: { bid_id: string; supplier_name: string; basis: string } | null; disclaimer: string; rubric_version: number;
  };
  criteria: Criterion[]; assessments: Assessment[]; findings: Finding[];
  history: { id: string; status: string; tender_version_number: number; is_current: boolean; created_at: string }[];
}
export interface DiffOp { op: "equal" | "delete" | "insert"; text: string }
export interface Change {
  id: string; change_type: string; req_key: string | null; old_text?: string; new_text?: string; new_description?: string;
  diff?: DiffOp[]; amendment_excerpt: string; amendment_page: number; citation_verified: boolean;
  match_confidence?: number; semantic_impact: string; rule_before?: Record<string, unknown>; rule_after?: Record<string, unknown>;
  old_deadline?: string; new_deadline?: string;
}
export interface Amendment {
  id: string; tender_id: string; title: string; status: string; provenance: Provenance; base_version: number;
  resulting_version: number | null; source_document_id: string;
  change_set: { changes?: Change[]; warnings?: string[]; summary?: string; new_deadline?: string | null; inference_mode?: string };
  impact: {
    preview?: Record<string, unknown>;
    propagation?: Record<string, unknown>;
    reassessment?: { checks_rerun: number; supplier_status_transitions: Record<string, number>;
      opened_bids: { bid_id: string; supplier_name: string; changes: Transition[] }[] };
  };
  workflow?: WorkflowRun;
}
export interface AuditEvent {
  id: number; event_type: string; actor_name: string | null; actor_role: string | null; organization_id: string | null;
  object_type: string; object_id: string; workflow_run_id: string | null; outcome: string;
  metadata: Record<string, unknown>; timestamp: string;
}
export interface Health {
  status: string; database: string; document_storage: string; inference_mode: string; effective_inference: string;
  models: Record<string, { status: string; model: string | null }>; recorded_fixtures: number; notes: string[];
}
