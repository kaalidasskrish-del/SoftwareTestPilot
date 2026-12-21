export interface Summary {
  total: number;
  passed: number;
  failed: number;
  not_run: number;
}

export interface Environment {
  id: number;
  kind: string;
  base_url: string;
}

export interface Project {
  id: number;
  key: string;
  name: string;
  description: string;
  environments: Environment[];
  run_count: number;
}

export interface RunSummary {
  run_id: string;
  kind: string;
  status: string;
  base_url: string;
  started_at: string | null;
  spec_title: string;
  spec_sha256: string;
  plan_hash: string;
  tool_version: string;
  summary: Summary;
}

export interface EvidenceRequest {
  method: string;
  url: string;
  json_body?: unknown;
}

export interface EvidenceResponse {
  status_code?: number | null;
  content_type?: string | null;
  body?: unknown;
  elapsed_ms?: number | null;
  error?: string | null;
}

export interface Evidence {
  request?: EvidenceRequest | null;
  response?: EvidenceResponse | null;
}

export type Outcome = "passed" | "failed" | "not_run";

export interface TestResult {
  test_id: string;
  name: string;
  operation: string;
  check: string;
  risk: string;
  outcome: Outcome;
  expected: string;
  actual: string;
  reason?: string | null;
  evidence?: Evidence | null;
}

export interface Report {
  run_id?: string;
  project_key?: string;
  title: string;
  spec_title: string;
  spec_version: string;
  spec_sha256: string;
  plan_hash: string;
  base_url: string;
  generated_at: string;
  summary: Summary;
  results: TestResult[];
  gaps: string[];
}

export interface Health {
  status: string;
  version: string;
  auth_mode: string;
  database: string;
}

export interface Requirement {
  id: number;
  key: string;
  text: string;
  source: string;
  test_keys: string[];
}

export interface TraceTest {
  test_key: string;
  name: string;
  check: string;
  latest_outcome: Outcome | null;
}

export interface Traceability {
  project_key: string;
  run_count: number;
  requirements: {
    key: string;
    text: string;
    source: string;
    tests: TraceTest[];
  }[];
  unlinked_tests: { test_key: string; name: string; check: string }[];
}
