import { afterEach, describe, expect, it, vi } from "vitest";

import { okResult, llmFailedResult } from "@/components/__tests__/fixtures";
import { API_URL } from "@/lib/api/client";
import { askQuestion } from "@/lib/api/ask";

const body = { question: "Show bot traffic", index: "cic-ids2017", model_id: "fake" };

function mockFetch(status: number, payload: unknown) {
  vi.stubGlobal(
    "fetch",
    vi.fn(async () =>
      new Response(JSON.stringify(payload), {
        status,
        headers: { "content-type": "application/json" },
      }),
    ),
  );
}

afterEach(() => {
  vi.unstubAllGlobals();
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
});
