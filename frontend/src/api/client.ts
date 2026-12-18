/** Typed API client for Question Dedup Lite (/api/v1/*). */

export interface DedupConfig {
  confirmed_threshold: number;
  suspected_threshold: number;
  recall_top_k: number;
  representative_limit: number;
  enable_numeric_guardrail: boolean;
  enable_antonym_guardrail: boolean;
  length_ratio_penalty_weight: number;
}

export interface NamespaceItem {
  id: number;
  code: string;
  name: string;
  preset_type: string;
  description: string | null;
  created_at: string;
  config: DedupConfig;
}

export interface DiffSegment {
  op: "equal" | "delete" | "insert";
  text: string;
}

export interface GuardrailTrigger {
  rule: string;
  detail: string;
  diff_a: string[];
  diff_b: string[];
}

export interface CandidateHit {
  group_id: number;
  question_id: number;
  external_id: string | null;
  raw_text: string;
  scoring_text: string;
  source: string | null;
  question_type: string | null;
  retention_status: string;
  hit_rep_count: number;
  recall_score: number;
  final_score: number;
  raw_score: number;
  bleu_score: number;
  slide_edit_score: number;
  length_ratio: number;
  verdict: "confirmed_duplicate" | "suspected_duplicate" | "unique";
  is_variant: boolean;
  guardrails: GuardrailTrigger[];
  diff: DiffSegment[];
}

export interface DedupCheckResponse {
  namespace: string;
  verdict: "confirmed_duplicate" | "suspected_duplicate" | "unique";
  max_score: number;
  normalized: {
    recall_text: string;
    scoring_text: string;
    recall_hash: string;
    norm_version: string;
  };
  candidates: CandidateHit[];
  variants: CandidateHit[];
  tokens: { max: string[]; smart: string[] } | null;
  latency_ms: number;
}

export interface QuestionRecord {
  id: number;
  namespace_id: number;
  group_id: number;
  external_id: string | null;
  raw_text: string;
  recall_text: string;
  scoring_text: string;
  norm_version: string;
  retention_status: "kept" | "pending" | "discarded";
  is_representative: boolean;
  question_type: string | null;
  difficulty: string | null;
  grade: string | null;
  tags: string[];
  answer: string | null;
  analysis: string | null;
  source: string | null;
  batch_id: number | null;
  index_status: string;
  created_at: string | null;
  updated_at: string | null;
  diff_vs_anchor?: DiffSegment[];
}

export class ApiError extends Error {
  status: number;
  constructor(status: number, message: string) {
    super(message);
    this.status = status;
  }
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const res = await fetch(path, {
    credentials: "include",
    ...init,
    headers: {
      ...(init?.body instanceof FormData ? {} : { "Content-Type": "application/json" }),
      ...(init?.headers || {}),
    },
  });
  if (res.status === 204) {
    return undefined as T;
  }
  const text = await res.text();
  let data: unknown = null;
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      data = text;
    }
  }
  if (!res.ok) {
    const detail =
      typeof data === "object" && data !== null && "detail" in data
        ? String((data as { detail: unknown }).detail)
        : `HTTP ${res.status}`;
    throw new ApiError(res.status, detail);
  }
  return data as T;
}

export const api = {
  health: () => request<Record<string, unknown>>("/api/v1/health"),
  me: () => request<{ principal: string }>("/api/v1/auth/me"),
  login: (password: string) =>
    request<{ status: string }>("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify({ password }),
    }),
  logout: () => request<{ status: string }>("/api/v1/auth/logout", { method: "POST" }),

  listNamespaces: () => request<NamespaceItem[]>("/api/v1/namespaces"),
  createNamespace: (payload: {
    code: string;
    name: string;
    preset_type: string;
    description?: string;
  }) =>
    request<NamespaceItem>("/api/v1/namespaces", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  deleteNamespace: (code: string) =>
    request<void>(`/api/v1/namespaces/${encodeURIComponent(code)}`, { method: "DELETE" }),
  updateNamespaceConfig: (code: string, cfg: DedupConfig) =>
    request<DedupConfig>(`/api/v1/configs/namespaces/${encodeURIComponent(code)}`, {
      method: "PUT",
      body: JSON.stringify(cfg),
    }),

  overview: (namespace: string) =>
    request<{
      namespace: string;
      summary: {
        total_questions: number;
        unique_groups: number;
        kept_questions: number;
        pending_questions: number;
        discarded_questions: number;
        duplicate_rate: number;
        pending_groups_count: number;
        multi_member_groups_count: number;
        open_review_tasks_count: number;
      };
      top_duplicate_groups: Array<{
        group_id: number;
        member_count: number;
        kept_count: number;
        pending_count: number;
        distinct_sources: number;
        anchor_raw_text: string;
        anchor_scoring_text: string;
        anchor_source: string | null;
      }>;
    }>(`/api/v1/analytics/overview?namespace=${encodeURIComponent(namespace)}`),

  dedupCheck: (payload: Record<string, unknown>) =>
    request<DedupCheckResponse>("/api/v1/dedup/check", {
      method: "POST",
      body: JSON.stringify(payload),
    }),
  ingestQuestion: (payload: Record<string, unknown>) =>
    request<Record<string, unknown>>("/api/v1/questions/ingest", {
      method: "POST",
      body: JSON.stringify(payload),
    }),

  listGroups: (namespace: string, filterMode: string, page = 1, pageSize = 20) =>
    request<{
      total: number;
      page: number;
      page_size: number;
      items: Array<{
        id: number;
        anchor_question_id: number | null;
        anchor_raw_text: string;
        anchor_scoring_text: string;
        anchor_source: string | null;
        member_count: number;
        kept_count: number;
        pending_count: number;
        updated_at: string | null;
      }>;
    }>(
      `/api/v1/groups?namespace=${encodeURIComponent(namespace)}&filter_mode=${filterMode}&page=${page}&page_size=${pageSize}`
    ),
  getGroupDetail: (groupId: number) =>
    request<{
      id: number;
      namespace: string;
      anchor_question_id: number | null;
      member_count: number;
      kept_count: number;
      pending_count: number;
      members: QuestionRecord[];
      provenance_timeline: Array<{
        question_id: number;
        external_id: string | null;
        source: string | null;
        batch_id: number | null;
        retention_status: string;
        created_at: string | null;
      }>;
    }>(`/api/v1/groups/${groupId}`),
  updateRetention: (questionId: number, retention_status: "kept" | "pending" | "discarded") =>
    request<QuestionRecord>(`/api/v1/questions/${questionId}/retention`, {
      method: "PATCH",
      body: JSON.stringify({ retention_status }),
    }),
  microEditQuestion: (questionId: number, updates: Record<string, unknown>) =>
    request<QuestionRecord>(`/api/v1/questions/${questionId}`, {
      method: "PATCH",
      body: JSON.stringify(updates),
    }),
  setGroupAnchor: (groupId: number, anchor_question_id: number) =>
    request<Record<string, unknown>>(`/api/v1/groups/${groupId}/anchor`, {
      method: "POST",
      body: JSON.stringify({ anchor_question_id }),
    }),
  splitGroup: (groupId: number, question_ids: number[]) =>
    request<Record<string, unknown>>(`/api/v1/groups/${groupId}/split`, {
      method: "POST",
      body: JSON.stringify({ question_ids }),
    }),
  mergeGroups: (source_group_id: number, target_group_id: number) =>
    request<Record<string, unknown>>("/api/v1/groups/merge", {
      method: "POST",
      body: JSON.stringify({ source_group_id, target_group_id }),
    }),

  listReviews: (namespace: string, status = "open", page = 1) =>
    request<{
      total: number;
      items: Array<{
        id: number;
        task_type: string;
        status: string;
        score: number;
        guardrail_reasons: GuardrailTrigger[];
        source_group_id: number;
        target_group_id: number;
        source_question: QuestionRecord | null;
        target_question: QuestionRecord | null;
        diff: DiffSegment[];
        created_at: string | null;
      }>;
    }>(`/api/v1/reviews?namespace=${encodeURIComponent(namespace)}&status=${status}&page=${page}`),
  resolveReview: (taskId: number, action: "merge" | "dismiss") =>
    request<Record<string, unknown>>(`/api/v1/reviews/${taskId}/resolve`, {
      method: "POST",
      body: JSON.stringify({ action }),
    }),

  previewBatch: (file: File) => {
    const fd = new FormData();
    fd.append("file", file);
    return request<{
      file_token: string;
      filename: string;
      headers: string[];
      suggested_mapping: Record<string, unknown>;
      sample_rows: Array<Record<string, string>>;
    }>("/api/v1/batch/preview", { method: "POST", body: fd });
  },
  createBatchJob: (formData: FormData) =>
    request<Record<string, unknown>>("/api/v1/batch/jobs", { method: "POST", body: formData }),
  listBatchJobs: (namespace: string) =>
    request<Array<Record<string, unknown>>>(
      `/api/v1/batch/jobs?namespace=${encodeURIComponent(namespace)}`
    ),
  getBatchJob: (jobId: number) => request<Record<string, unknown>>(`/api/v1/batch/jobs/${jobId}`),
  getBatchItems: (jobId: number, verdict = "all", page = 1) =>
    request<{ total: number; items: Array<Record<string, unknown>> }>(
      `/api/v1/batch/jobs/${jobId}/items?verdict=${verdict}&page=${page}&page_size=30`
    ),

  browseQuestions: (params: Record<string, string>) => {
    const qs = new URLSearchParams(params).toString();
    return request<{ total: number; items: QuestionRecord[] }>(`/api/v1/questions?${qs}`);
  },

  listApiKeys: () => request<Array<Record<string, unknown>>>("/api/v1/api-keys"),
  createApiKey: (name: string) =>
    request<Record<string, unknown>>("/api/v1/api-keys", {
      method: "POST",
      body: JSON.stringify({ name }),
    }),
  revokeApiKey: (id: number) => request<void>(`/api/v1/api-keys/${id}`, { method: "DELETE" }),

  indexStatus: () => request<{ total_docs: number; unique_tokens: number }>("/api/v1/ops/index-status"),
  triggerReindex: () => request<Record<string, unknown>>("/api/v1/ops/reindex", { method: "POST" }),
};
