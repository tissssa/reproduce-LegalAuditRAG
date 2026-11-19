export type GatewayAnswer = {
  answer: {
    answer: string;
    citations: string[];
    validity: "tentative" | "valid" | "invalid";
  };
  allowed: boolean;
  reasons: string[];
  violated_rules: string[];
  audit_hash: string;
};

export type BatchSummary = {
  total: number;
  allowed: number;
  blocked: number;
  failed: number;
  rag_hit_rate: number;
  validator_allow_rate: number;
  latency_total_ms: { p50: number; p95: number; p99: number };
  latency_rag_ms: { p50: number; p95: number; p99: number };
  latency_llm_ms: { p50: number; p95: number; p99: number };
  latency_validator_ms: { p50: number; p95: number; p99: number };
  errors: string[];
};

export type BatchRunResponse = {
  run_id: string;
  file_path: string;
  download_url: string;
  summary: BatchSummary;
};

export type IngestionPreview = {
  session_id: string;
  text: string;
  jurisdiction_hint: string | null;
  law_family_hint?: string | null;
  language: string | null;
  file_path: string | null;
};

export type CommitResult = {
  session_id: string;
  reasoner_refreshed: boolean;
  statuses_synced?: boolean;
  indexed_chunks?: number | null;
  vector_upserts?: number | null;
  message?: string | null;
};

export type ProvisionMapEntry = {
  legal_topic: string;
  legal_function: string;
  legal_instrument?: string;
};

export type LawProfileResponse = {
  law_family: string;
  jurisdiction: string;
  legal_instrument: string;
  citation_patterns: string[];
  provision_map: Record<string, ProvisionMapEntry>;
  iri_keywords: string[];
  query_label_aliases: string[];
  jurisdiction_aliases: string[];
  supersession_query_patterns: string[];
  conflict_law_pairs: [string, string][];
  consent_article_numbers: string[];
  builtin?: boolean;
  is_builtin?: boolean;
};
