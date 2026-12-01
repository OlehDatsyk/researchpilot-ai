export type Role = "owner" | "admin" | "researcher" | "viewer";
export type Depth = "quick" | "standard" | "deep";

export interface User {
  id: string;
  email: string;
  full_name: string;
  created_at: string;
}

export interface Workspace {
  id: string;
  name: string;
  description: string;
  created_at: string;
  role: Role | null;
}

export interface Member {
  id: string;
  user_id: string;
  email: string;
  full_name: string;
  role: Role;
  created_at: string;
}

export interface RunSummary {
  id: string;
  status: string;
  depth: Depth;
  progress: number;
  current_step: string | null;
  created_at: string;
  started_at: string | null;
  finished_at: string | null;
  error_message: string | null;
}

export interface Task {
  id: string;
  step_key: string;
  step_order: number;
  title: string;
  status: "pending" | "running" | "completed" | "failed" | "skipped";
  started_at: string | null;
  finished_at: string | null;
  detail: string;
  error: string | null;
}

export interface Run extends RunSummary {
  project_id: string;
  ai_provider: string | null;
  ai_model: string | null;
  search_provider: string | null;
  stats: Record<string, number>;
  limitations: string[];
  attempt: number;
  cancel_requested: boolean;
  pause_requested: boolean;
  tasks: Task[];
}

export interface Project {
  id: string;
  workspace_id: string;
  title: string;
  question: string;
  objectives: string[];
  depth: Depth;
  source_categories: string[];
  instructions: string;
  status: string;
  created_at: string;
  updated_at: string;
  source_count: number;
  report_id: string | null;
  latest_run: RunSummary | null;
}

export interface Source {
  id: string;
  project_id: string;
  title: string;
  url: string;
  domain: string;
  publisher: string;
  published_date: string | null;
  published_date_basis: "provider_reported" | "page_metadata" | null;
  retrieved_at: string;
  excerpt: string;
  page_excerpt: string;
  category: string;
  relevance_score: number;
  provider_rank: number | null;
  accessibility_status: string;
  http_status: number | null;
  accessibility_checked_at: string | null;
  user_rating: "useful" | "unreliable" | null;
  notes: string;
  is_saved: boolean;
  excluded_from_report: boolean;
  duplicate_of_id: string | null;
  created_at: string;
  project_title: string | null;
  cited_in_report: boolean;
}

export interface SourcePage {
  items: Source[];
  total: number;
  page: number;
  page_size: number;
}

export interface Collection {
  id: string;
  name: string;
  description: string;
  created_at: string;
  source_count: number;
}

export interface Statement {
  statement: string;
  kind: "evidence" | "interpretation";
  source_refs: string[];
  support_level: "multiple_sources" | "single_source" | "no_citation";
  low_overlap: boolean;
}

export interface CitedText {
  text: string;
  source_refs: string[];
  support_level: Statement["support_level"];
}

export interface EvidenceRef {
  source_ref: string;
  excerpt: string;
  selection_method: string;
  topic?: string;
}

export interface BibEntry {
  ref: string;
  source_id: string;
  title: string;
  url: string;
  domain: string;
  publisher: string;
  published_date: string | null;
  published_date_basis: string | null;
  retrieved_at: string | null;
  accessibility_status: string | null;
  category: string | null;
}

export interface ReportContent {
  title: string;
  question: string;
  objectives: string[];
  depth: Depth;
  depth_label: string;
  generated_at: string;
  generation_mode: "ai" | "sources_only";
  ai_provider: string | null;
  ai_model: string | null;
  search_provider: string | null;
  interpretation: string;
  executive_summary: CitedText | null;
  methodology: string;
  key_findings: Statement[];
  topics: {
    name: string;
    objective: string;
    analysis: string;
    findings: Statement[];
    agreements: Statement[];
    contradictions: Statement[];
    evidence: EvidenceRef[];
  }[];
  trends: Statement[];
  supporting_evidence: EvidenceRef[];
  contradictory_evidence: (Statement & { topic: string })[];
  recommendations: Statement[];
  limitations: string[];
  open_questions: string[];
  missing_information: string[];
  conclusion: CitedText | null;
  bibliography: BibEntry[];
  citation_stats: {
    statements: number;
    cited_statements: number;
    unsupported_statements: number;
    invalid_citations_removed: number;
  };
  notice: string;
}

export interface Report {
  id: string;
  project_id: string;
  run_id: string | null;
  title: string;
  generation_mode: string;
  content: ReportContent;
  created_at: string;
  updated_at: string;
}

export interface Conversation {
  id: string;
  project_id: string;
  title: string;
  created_at: string;
}

export interface ChatCitation {
  ref: string;
  source_id: string;
  title: string;
  url: string;
  domain: string;
}

export interface Message {
  id: string;
  role: "user" | "assistant";
  content: string;
  payload: {
    evidence_sufficient?: boolean;
    evidence_statements?: { statement: string; source_refs: string[]; supported: boolean }[];
    interpretation?: string;
    citations?: ChatCitation[];
    invalid_citations_removed?: number;
    notice?: string;
    provider?: string;
    model?: string;
  };
  created_at: string;
}

export interface DepthProfile {
  key: Depth;
  label: string;
  max_queries: number;
  max_sources: number;
  pages_to_check: number;
  description: string;
  limitations: string;
}

export interface SystemStatus {
  version: string;
  environment: string;
  search: {
    configured: boolean;
    active_provider: string | null;
    active_label: string | null;
    available_providers: string[];
    message: string | null;
  };
  ai: {
    configured: boolean;
    active_provider: string | null;
    active_label: string | null;
    model: string | null;
    available_providers: string[];
    message: string | null;
  };
  features: { page_fetching: boolean; password_reset_email: boolean; cost_estimates: boolean };
  depths: DepthProfile[];
}

export interface UsageTotals {
  research_runs: number;
  search_requests: number;
  ai_requests: number;
  page_fetches: number;
  input_tokens: number;
  output_tokens: number;
  estimated_cost_usd: number | null;
  ai_requests_without_pricing: number;
}

export interface Dashboard {
  total_projects: number;
  projects_by_status: Record<string, number>;
  completed_reports: number;
  research_in_progress: number;
  saved_sources: number;
  total_sources: number;
  recent_searches: {
    id: string;
    query: string;
    status: string;
    result_count: number;
    provider: string;
    project_id: string;
    created_at: string;
  }[];
  recent_projects: { id: string; title: string; status: string; depth: Depth; updated_at: string }[];
  activity: { date: string; runs: number; searches: number; sources: number }[];
  usage_this_month: UsageTotals;
}

export interface Usage {
  period_days: number;
  daily: { date: string; search_requests: number; ai_requests: number; research_runs: number; tokens: number; estimated_cost_usd: number }[];
  by_provider: {
    kind: string;
    provider: string;
    model: string;
    requests: number;
    failed: number;
    input_tokens: number;
    output_tokens: number;
    estimated_cost_usd: number | null;
  }[];
  totals: UsageTotals;
  failed_requests: number;
  pricing_configured: boolean;
  cost_notice: string;
  limits: Record<string, number>;
}

export interface AuditEvent {
  id: string;
  action: string;
  user_email: string | null;
  target_type: string;
  target_id: string;
  details: Record<string, unknown>;
  created_at: string;
}
