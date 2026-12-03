import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, describe, expect, it, vi } from "vitest";

import { AskPage } from "@/components/AskPage";
import type { Outcome } from "@/lib/api/ask";
import type { GenerationResult } from "@/lib/api/client";

import { cicIndex, okResult } from "./fixtures";

const mocks = vi.hoisted(() => ({ askQuestion: vi.fn(), loadOptions: vi.fn() }));
vi.mock("@/lib/api/ask", () => mocks);

const secondIndex = { ...cicIndex, name: "other-index" };
const models = [
  { id: "deepseek", model: "deepseek/deepseek-v4.1-flash-1017", provider_order: ["DeepInfra"] },
  { id: "fake", model: "fake", provider_order: [] },
];

afterEach(() => {
  vi.clearAllMocks();
});

describe("AskPage", () => {
  it("defaults to the first index and model, submits on ⌘⏎ and disables the button while running", async () => {
    mocks.loadOptions.mockResolvedValue({
      kind: "result",
      result: { indices: [cicIndex, secondIndex], models },
    });
    let finish!: (o: Outcome<GenerationResult>) => void;
    mocks.askQuestion.mockReturnValue(
      new Promise<Outcome<GenerationResult>>((resolve) => {
        finish = resolve;
      }),
    );

    render(<AskPage />);

    const question = await screen.findByLabelText("Question");
    expect(screen.getByRole("combobox", { name: "Index" })).toHaveTextContent("cic-ids2017");
    const modelTrigger = screen.getByRole("combobox", { name: "Model" });
    expect(modelTrigger).toHaveTextContent("deepseek");
    // the trigger shows just the id, not the full model name
    expect(modelTrigger).not.toHaveTextContent("deepseek/");

    fireEvent.change(question, { target: { value: "Show bot traffic on Friday morning" } });
    fireEvent.keyDown(question, { key: "Enter", metaKey: true });

    expect(mocks.askQuestion).toHaveBeenCalledWith({
      question: "Show bot traffic on Friday morning",
      index: "cic-ids2017",
      model_id: "deepseek",
    });
    const running = screen.getByRole("button", { name: /Running/ });
    expect(running).toBeDisabled();

    // a second ⌘⏎ while running does not send another request
    fireEvent.keyDown(question, { key: "Enter", metaKey: true });
    expect(mocks.askQuestion).toHaveBeenCalledTimes(1);

    await act(async () => {
      finish({ kind: "result", result: okResult });
    });
    await waitFor(() => expect(screen.getByRole("button", { name: "Ask" })).toBeEnabled());
    expect(screen.getByRole("status")).toHaveTextContent("OK");
  });

  it("submits on Ctrl+Enter and re-enables the button after an error", async () => {
    mocks.loadOptions.mockResolvedValue({ kind: "result", result: { indices: [cicIndex], models } });
    mocks.askQuestion.mockResolvedValue({ kind: "error", message: "unknown model: nope" });

    render(<AskPage />);
    const question = await screen.findByLabelText("Question");
    fireEvent.change(question, { target: { value: "anything" } });
    fireEvent.keyDown(question, { key: "Enter", ctrlKey: true });

    expect(await screen.findByRole("alert")).toHaveTextContent("unknown model: nope");
    expect(screen.getByRole("button", { name: "Ask" })).toBeEnabled();
  });

  it("re-enables the button even if the request throws", async () => {
    mocks.loadOptions.mockResolvedValue({ kind: "result", result: { indices: [cicIndex], models } });
    mocks.askQuestion.mockRejectedValue(new Error("boom"));
    vi.spyOn(console, "error").mockImplementation(() => {});

    render(<AskPage />);
    const question = await screen.findByLabelText("Question");
    fireEvent.change(question, { target: { value: "anything" } });
    fireEvent.keyDown(question, { key: "Enter", metaKey: true });

    await waitFor(() => expect(screen.getByRole("button", { name: "Ask" })).toBeEnabled());
  });

  it("describes the selected index with the span of the loaded data", async () => {
    mocks.loadOptions.mockResolvedValue({ kind: "result", result: { indices: [cicIndex], models } });
    render(<AskPage />);
    expect(await screen.findByText(/data loaded: 7 Jul 2017 11:59–15:59 UTC/)).toBeInTheDocument();
    expect(screen.queryByText(/3–7 Jul 2017/)).not.toBeInTheDocument();
  });

  it("says when an index has no data loaded", async () => {
    const empty = { ...cicIndex, doc_count: 0, loaded_span: null };
    mocks.loadOptions.mockResolvedValue({ kind: "result", result: { indices: [empty], models } });
    render(<AskPage />);
    expect(await screen.findByText(/no data loaded yet/)).toBeInTheDocument();
  });
});
