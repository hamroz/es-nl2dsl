import createClient from "openapi-fetch";

import type { components, paths } from "./schema";

export const API_URL = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";

export const api = createClient<paths>({
  baseUrl: API_URL,
  // Look `fetch` up per request rather than capturing it at import time.
  fetch: (request) => globalThis.fetch(request),
});

type Schemas = components["schemas"];
export type GenerationResult = Schemas["GenerationResult"];
export type ExecutionResult = Schemas["ExecutionResult"];
export type Check = Schemas["Check"];
export type IndexSummary = Schemas["IndexSummary"];
export type ModelSummary = Schemas["ModelSummary"];
export type AskRequest = Schemas["AskRequest"];
