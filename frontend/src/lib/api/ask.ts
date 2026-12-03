import {
  API_URL,
  api,
  type AskRequest,
  type GenerationResult,
  type IndexSummary,
  type ModelSummary,
} from "./client";

export type Outcome<T> = { kind: "result"; result: T } | { kind: "error"; message: string };

type ValidationItem = { loc?: (string | number)[]; msg?: string };

/** Turn a FastAPI error body (`{detail: string}` or `{detail: [...]}`) into one line. */
export function errorMessage(body: unknown, status: number): string {
  const detail = (body as { detail?: unknown } | null | undefined)?.detail;
  if (typeof detail === "string" && detail) return detail;
  if (Array.isArray(detail) && detail.length > 0) {
    return (detail as ValidationItem[])
      .map((d) => {
        const field = (d.loc ?? []).filter((p) => p !== "body").join(".");
        return field ? `${field}: ${d.msg ?? "invalid"}` : (d.msg ?? "invalid");
      })
      .join("; ");
  }
  return `The API answered with HTTP ${status}.`;
}

function unreachable(): Outcome<never> {
  return { kind: "error", message: `Can't reach the API at ${API_URL}` };
}

/**
 * `size` has a server-side default, which the generated type marks as required. Leaving it
 * out lets the API apply its own default instead of the UI repeating the number.
 */
export type AskInput = Omit<AskRequest, "size"> & { size?: number };

export async function askQuestion(input: AskInput): Promise<Outcome<GenerationResult>> {
  try {
    const { data, error, response } = await api.POST("/ask", { body: input as AskRequest });
    if (data) return { kind: "result", result: data };
    // A 502 still carries a full GenerationResult (failed at the model call).
    if (response.status === 502 && error && typeof error === "object" && "status" in error) {
      return { kind: "result", result: error };
    }
    return { kind: "error", message: errorMessage(error, response.status) };
  } catch {
    return unreachable();
  }
}

export type Options = { indices: IndexSummary[]; models: ModelSummary[] };

export async function loadOptions(): Promise<Outcome<Options>> {
  try {
    const [idx, mdl] = await Promise.all([api.GET("/indices"), api.GET("/models")]);
    if (!idx.data) return { kind: "error", message: errorMessage(idx.error, idx.response.status) };
    if (!mdl.data) return { kind: "error", message: errorMessage(mdl.error, mdl.response.status) };
    // openapi-fetch widens the `[start, end]` tuple to `string[]`; rebuild it.
    const indices: IndexSummary[] = idx.data.map((i) => ({
      ...i,
      data_span: [i.data_span[0], i.data_span[1]],
    }));
    return { kind: "result", result: { indices, models: mdl.data } };
  } catch {
    return unreachable();
  }
}
