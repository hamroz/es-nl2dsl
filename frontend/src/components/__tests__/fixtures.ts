import type { components } from "@/lib/api/schema";

type GenerationResult = components["schemas"]["GenerationResult"];
type IndexSummary = components["schemas"]["IndexSummary"];

export const cicIndex: IndexSummary = {
  name: "cic-ids2017",
  description: "CIC-IDS2017 network flows",
  doc_count: 2830743,
  data_span: ["2017-07-03T11:00:00Z", "2017-07-08T00:00:00Z"],
  loaded_span: ["2017-07-07T11:59:10Z", "2017-07-07T15:59:50Z"],
};

const llm: NonNullable<GenerationResult["llm"]> = {
  content: "{}",
  model: "qwen/qwen3-32b",
  provider: "DeepInfra",
  usage: { prompt_tokens: 1834, completion_tokens: 212, reasoning_tokens: null },
  cost_usd: 0.000123,
  latency_ms: 1432.6,
  finish_reason: "stop",
};

const base = {
  question: "Show bot traffic on Friday morning",
  index: "cic-ids2017",
  model_id: "qwen3-32b",
  checks: [],
  default_window_applied: false,
  timings: { llm_ms: 1432.6, validate_ms: 2.1, execute_ms: 35.4, total_ms: 1480.2 },
} satisfies Partial<GenerationResult>;

export const okResult: GenerationResult = {
  ...base,
  status: "ok",
  stage: null,
  llm,
  es_query: {
    query: { bool: { filter: [{ term: { attack_type: "Bot" } }] } },
    size: 20,
  },
  checks: [
    { name: "fields_known", passed: true, detail: "All fields exist." },
    { name: "hit_count_cap", passed: true, detail: "Matches 2 documents (limit 10,000)." },
  ],
  execution: {
    total: 2,
    took_ms: 12,
    blocked: false,
    checks: [],
    hits: [
      {
        _id: "a1",
        _source: {
          "@timestamp": "2017-07-07T09:34:12.123Z",
          src_ip: "192.168.10.15",
          src_port: 51234,
          dst_ip: "205.174.165.73",
          dst_port: 8080,
          protocol: "tcp",
          bytes_out: 1024,
          bytes_in: 5120,
          attack_type: "Bot",
        },
      },
      {
        _id: "a2",
        _source: {
          "@timestamp": "2017-07-07T09:35:00Z",
          src_ip: "192.168.10.9",
          src_port: 49152,
          dst_ip: "205.174.165.73",
          dst_port: 8080,
          protocol: "tcp",
          bytes_out: 98765,
          bytes_in: 12,
          attack_type: "Bot",
        },
      },
    ],
  },
};

export const abstainedResult: GenerationResult = {
  ...base,
  question: "What's the weather today?",
  status: "abstained",
  stage: null,
  llm,
  ir: {
    reasoning: "Not about network flows.",
    abstain: true,
    abstain_reason: "This is not a question about the indexed network flows.",
    time_range: null,
    where: { filter: [], should: [], must_not: [], minimum_should_match: null },
    size: null,
    sort: [],
    fields: null,
  },
};

export const blockedResult: GenerationResult = {
  ...base,
  question: "Show port scan flows",
  status: "blocked",
  stage: "policy",
  llm,
  default_window_applied: true,
  checks: [
    { name: "fields_known", passed: true, detail: "All fields exist." },
    {
      name: "known_values",
      passed: false,
      detail: "attack_type: 'Port Scan' is not in the data. Closest: PortScan.",
    },
  ],
};

export const llmFailedResult: GenerationResult = {
  ...base,
  status: "failed",
  stage: "llm",
  error: "OpenRouter 429: rate limited",
  raw_output: null,
  timings: { llm_ms: 812.4, validate_ms: 0, execute_ms: 0, total_ms: 815.0 },
};

export const parseFailedResult: GenerationResult = {
  ...base,
  status: "failed",
  stage: "parse",
  llm,
  error: "Model output is not valid JSON (finish_reason=length).",
  raw_output: '{"reasoning": "Bot traffic maps to',
};

export const executeFailedResult: GenerationResult = {
  ...base,
  status: "failed",
  stage: "execute",
  llm,
  error: "search_phase_execution_exception",
  raw_output: '{"reasoning": "ok"}',
  es_query: { query: { match_all: {} } },
};
