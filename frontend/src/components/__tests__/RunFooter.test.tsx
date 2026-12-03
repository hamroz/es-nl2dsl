import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { RunFooter } from "@/components/RunFooter";

import { llmFailedResult, okResult } from "./fixtures";

describe("RunFooter", () => {
  it("shows every field of a full run", () => {
    render(<RunFooter result={okResult} />);
    const footer = screen.getByRole("region", { name: "Run details" });
    expect(footer).toHaveTextContent("qwen3-32b");
    expect(footer).toHaveTextContent("qwen/qwen3-32b");
    expect(footer).toHaveTextContent("DeepInfra");
    expect(footer).toHaveTextContent("1,433 ms");
    expect(footer).toHaveTextContent("1,480 ms");
    expect(footer).toHaveTextContent("1,834 in / 212 out");
    expect(footer).toHaveTextContent("$0.000123");
  });

  it("RunFooter hides null fields", () => {
    const result = {
      ...okResult,
      llm: { ...okResult.llm!, provider: null, cost_usd: null },
    };
    render(<RunFooter result={result} />);
    const footer = screen.getByRole("region", { name: "Run details" });
    expect(footer).not.toHaveTextContent("Provider");
    expect(footer).not.toHaveTextContent("Cost");
    expect(footer).not.toHaveTextContent("$");
    expect(footer).toHaveTextContent("Tokens");
  });

  it("omits token and cost fields when there was no model response", () => {
    render(<RunFooter result={llmFailedResult} />);
    const footer = screen.getByRole("region", { name: "Run details" });
    expect(footer).toHaveTextContent("qwen3-32b");
    expect(footer).not.toHaveTextContent("Tokens");
    expect(footer).not.toHaveTextContent("Provider");
    expect(footer).not.toHaveTextContent("$");
    expect(footer).toHaveTextContent("812 ms");
  });

  it("hides tokens and cost for the fake model, which reports neither", () => {
    const result = {
      ...okResult,
      model_id: "fake",
      llm: { ...okResult.llm!, model: "fake", provider: "fake", usage: null, cost_usd: null },
    };
    render(<RunFooter result={result} />);
    const footer = screen.getByRole("region", { name: "Run details" });
    expect(footer).not.toHaveTextContent("Tokens");
    expect(footer).not.toHaveTextContent("Cost");
    expect(footer).toHaveTextContent("Provider");
  });
});
