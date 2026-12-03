import {
  API_URL,
  api,
  type AskRequest,
  type GenerationResult,
  type IndexSummary,
  type ModelSummary,
} from "./client";

export type Outcome<T> = { kind: "result"; result: T } | { kind: "error"; message: string };

/** Turn a FastAPI error body (`{detail: string}` or `{detail: [...]}`) into one line. */
export function errorMessage(body: unknown, status: number): string {
  const detail = isObject(body) ? body.detail : undefined;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return detail
      .map((d: unknown) => {
        const msg = isObject(d) && typeof d.msg === "string" ? d.msg : "invalid";
        const loc = isObject(d) && Array.isArray(d.loc) ? d.loc : [];
        const field = loc.filter((p) => p !== "body").join(".");
        return field ? `${field}: ${msg}` : msg;
      })
      .join("; ");
  }
  return `The API answered with HTTP ${status}.`;
}

function isObject(x: unknown): x is Record<string, unknown> {
  return typeof x === "object" && x !== null && !Array.isArray(x);
}

const STATUSES = new Set(["ok", "abstained", "blocked", "failed"]);

function isGenerationResult(x: unknown): x is GenerationResult {
  return (
    isObject(x) &&
    typeof x.status === "string" &&
    STATUSES.has(x.status) &&
    Array.isArray(x.checks) &&
    isObject(x.timings)
  );
}

function isSpan(x: unknown): x is [string, string] {
  return Array.isArray(x) && x.length === 2 && x.every((s) => typeof s === "string");
}

function toIndex(x: unknown): IndexSummary {
  const span = isObject(x) ? x.data_span : undefined;
  const loaded = isObject(x) ? x.loaded_span : undefined;
  if (
    !isObject(x) ||
    typeof x.name !== "string" ||
    !isSpan(span) ||
    (loaded != null && !isSpan(loaded))
  ) {
    throw new Error(`malformed index summary: ${JSON.stringify(x)}`);
  }
  return {
    name: x.name,
    description: typeof x.description === "string" ? x.description : "",
    doc_count: typeof x.doc_count === "number" ? x.doc_count : 0,
    data_span: [span[0], span[1]],
    loaded_span: loaded == null ? null : [loaded[0], loaded[1]],
  };
}

function toModel(x: unknown): ModelSummary {
  if (!isObject(x) || typeof x.id !== "string" || typeof x.model !== "string") {
    throw new Error(`malformed model summary: ${JSON.stringify(x)}`);
  }
  return {
    id: x.id,
    model: x.model,
    provider_order: Array.isArray(x.provider_order) ? x.provider_order.map(String) : [],
  };
}

type Sent = { response: Response; data?: unknown; error?: unknown };

/**
 * Only a failed `fetch` (which rejects with a TypeError) means the API is unreachable.
 * Bodies are read as text here and parsed by the caller, so a malformed body is reported
 * as an unexpected response with its HTTP status, never as "can't reach".
 */
async function send(call: () => Promise<Sent>): Promise<Sent | Outcome<never>> {
  try {
    return await call();
  } catch (e) {
    if (e instanceof TypeError) return { kind: "error", message: `Can't reach the API at ${API_URL}` };
    return unexpected(e);
  }
}

function unexpected(e: unknown, status?: number): Outcome<never> {
  console.error("Unexpected response from the API", e);
  const suffix = status === undefined ? "" : ` (HTTP ${status})`;
  return { kind: "error", message: `Unexpected response from the API${suffix}` };
}

function isOutcome(x: Sent | Outcome<never>): x is Outcome<never> {
  return "kind" in x;
}

function parseJson(text: unknown): unknown {
  return JSON.parse(typeof text === "string" ? text : "");
}

/**
 * `size` has a server-side default, which the generated type marks as required. Leaving it
 * out lets the API apply its own default instead of the UI repeating the number.
 */
export type AskInput = Omit<AskRequest, "size"> & { size?: number };

export async function askQuestion(input: AskInput): Promise<Outcome<GenerationResult>> {
  const sent = await send(() => api.POST("/ask", { body: input as AskRequest, parseAs: "text" }));
  if (isOutcome(sent)) return sent;
  const { response, data, error } = sent;
  try {
    if (response.ok) {
      const body = parseJson(data);
      if (!isGenerationResult(body)) throw new Error("body is not a GenerationResult");
      return { kind: "result", result: body };
    }
    // A 502 still carries a full GenerationResult (failed at the model call).
    if (response.status === 502 && isGenerationResult(error)) return { kind: "result", result: error };
    return { kind: "error", message: errorMessage(error, response.status) };
  } catch (e) {
    return unexpected(e, response.status);
  }
}

export type Options = { indices: IndexSummary[]; models: ModelSummary[] };

export async function loadOptions(): Promise<Outcome<Options>> {
  const [idx, mdl] = await Promise.all([
    send(() => api.GET("/indices", { parseAs: "text" })),
    send(() => api.GET("/models", { parseAs: "text" })),
  ]);
  if (isOutcome(idx)) return idx;
  if (isOutcome(mdl)) return mdl;
  const lists: unknown[][] = [];
  for (const { response, data, error } of [idx, mdl]) {
    if (!response.ok) return { kind: "error", message: errorMessage(error, response.status) };
    try {
      const body = parseJson(data);
      if (!Array.isArray(body)) throw new Error("expected a JSON array");
      lists.push(body);
    } catch (e) {
      return unexpected(e, response.status);
    }
  }
  try {
    return { kind: "result", result: { indices: lists[0].map(toIndex), models: lists[1].map(toModel) } };
  } catch (e) {
    return unexpected(e, 200);
  }
}
