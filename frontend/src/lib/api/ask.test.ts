import { afterEach, describe, expect, it, vi } from "vitest";

import { cicIndex, llmFailedResult, okResult } from "@/components/__tests__/fixtures";
import { askQuestion, loadOptions } from "@/lib/api/ask";
import { API_URL } from "@/lib/api/client";

const body = { question: "Show bot traffic", index: "cic-ids2017", model_id: "fake" };

function respond(status: number, payload: unknown, raw = false) {
  return new Response(raw ? (payload as string) : JSON.stringify(payload), {
    status,
    headers: { "content-type": raw ? "text/html" : "application/json" },
  });
}

function mockFetch(status: number, payload: unknown, raw = false) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () => respond(status, payload, raw)),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
  vi.restoreAllMocks();
});

describe("askQuestion", () => {
  it("returns the result on 200", async () => {
    mockFetch(200, okResult);
    expect(await askQuestion(body)).toEqual({ kind: "result", result: okResult });
  });

  it("treats a 502 body as a result (failed at the model call)", async () => {
    mockFetch(502, llmFailedResult);
    expect(await askQuestion(body)).toEqual({ kind: "result", result: llmFailedResult });
  });

  it.each([404, 503])("shows the detail text on %i", async (status) => {
    mockFetch(status, { detail: "unknown model: nope" });
    expect(await askQuestion(body)).toEqual({ kind: "error", message: "unknown model: nope" });
  });

  it("joins validation messages on 422", async () => {
    mockFetch(422, {
      detail: [{ loc: ["body", "question"], msg: "String should have at least 3 characters", type: "x" }],
    });
    expect(await askQuestion(body)).toEqual({
      kind: "error",
      message: "question: String should have at least 3 characters",
    });
  });

  it("tolerates malformed validation items", async () => {
    mockFetch(422, { detail: [null, { msg: "bad" }] });
    expect(await askQuestion(body)).toEqual({ kind: "error", message: "invalid; bad" });
  });

  it("explains a network error", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () => {
        throw new TypeError("fetch failed");
      }),
    );
    expect(await askQuestion(body)).toEqual({
      kind: "error",
      message: `Can't reach the API at ${API_URL}`,
    });
  });

  it("reports a non-JSON 200 body as an unexpected response, not as unreachable", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    mockFetch(200, "<html>proxy error</html>", true);
    expect(await askQuestion(body)).toEqual({
      kind: "error",
      message: "Unexpected response from the API (HTTP 200)",
    });
    expect(logged).toHaveBeenCalled();
  });

  it("reports a 200 body that is not a generation result as unexpected", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    mockFetch(200, { hello: "world" });
    expect(await askQuestion(body)).toEqual({
      kind: "error",
      message: "Unexpected response from the API (HTTP 200)",
    });
    expect(logged).toHaveBeenCalled();
  });
});

describe("loadOptions", () => {
  function mockRoutes(indices: unknown, models: unknown, raw = false) {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (req: Request) =>
        req.url.endsWith("/indices") ? respond(200, indices, raw) : respond(200, models),
      ),
    );
  }

  it("returns indices and models", async () => {
    const models = [{ id: "fake", model: "fake", provider_order: [] }];
    mockRoutes([cicIndex], models);
    expect(await loadOptions()).toEqual({ kind: "result", result: { indices: [cicIndex], models } });
  });

  it("accepts an index with no loaded data (loaded_span null or absent)", async () => {
    const empty = { ...cicIndex, doc_count: 0, loaded_span: null };
    const older: Record<string, unknown> = { ...cicIndex };
    delete older.loaded_span; // an API from before loaded_span existed
    mockRoutes([empty, older], []);
    expect(await loadOptions()).toEqual({
      kind: "result",
      result: { indices: [empty, { ...older, loaded_span: null }], models: [] },
    });
  });

  it.each([
    [409, "Index cic-ids2017 has no data yet: run `make fixture` or `es-nl2dsl ingest cic`"],
    [502, "Elasticsearch rejected the reader credentials; re-run setup"],
    [503, "Elasticsearch unavailable"],
    [500, "Internal server error"],
  ])("shows the /indices error detail on %i", async (status, detail) => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async (req: Request) =>
        req.url.endsWith("/indices") ? respond(status, { detail }) : respond(200, []),
      ),
    );
    expect(await loadOptions()).toEqual({ kind: "error", message: detail });
  });

  it("reports an index without a data span as unexpected", async () => {
    const logged = vi.spyOn(console, "error").mockImplementation(() => {});
    mockRoutes([{ name: "x", description: "", doc_count: 1 }], []);
    expect(await loadOptions()).toEqual({
      kind: "error",
      message: "Unexpected response from the API (HTTP 200)",
    });
    expect(logged).toHaveBeenCalled();
  });

  it("reports a non-JSON body as unexpected", async () => {
    vi.spyOn(console, "error").mockImplementation(() => {});
    mockRoutes("<html></html>", [], true);
    expect(await loadOptions()).toEqual({
      kind: "error",
      message: "Unexpected response from the API (HTTP 200)",
    });
  });
});
