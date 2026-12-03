import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { StatusBanner } from "@/components/StatusBanner";

import {
  abstainedResult,
  blockedResult,
  executeFailedResult,
  llmFailedResult,
  okResult,
  parseFailedResult,
} from "./fixtures";

describe("StatusBanner", () => {
  it("shows OK as a word, not only a colour", () => {
    render(<StatusBanner result={okResult} />);
    expect(screen.getByRole("status")).toHaveTextContent("OK");
  });

  it("Status banner shows abstain reason", () => {
    render(<StatusBanner result={abstainedResult} />);
    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent("Abstained");
    expect(banner).toHaveTextContent("This is not a question about the indexed network flows.");
  });

  it("Status banner shows stage and error on failure", () => {
    render(<StatusBanner result={llmFailedResult} />);
    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent("Failed");
    expect(banner).toHaveTextContent("Model call");
    expect(banner).toHaveTextContent("OpenRouter 429: rate limited");
  });

  it("names an unexpected error as Internal error", () => {
    render(<StatusBanner result={{ ...llmFailedResult, stage: "internal", error: "internal error: RuntimeError: x" }} />);
    expect(screen.getByRole("status")).toHaveTextContent("Internal error");
  });

  it("names a failure before the model call as Setup", () => {
    render(<StatusBanner result={{ ...llmFailedResult, stage: null, error: "boom" }} />);
    expect(screen.getByRole("status")).toHaveTextContent("Setup");
  });

  it("Blocked banner lists failed checks in plain words", () => {
    render(<StatusBanner result={blockedResult} />);
    const banner = screen.getByRole("status");
    expect(banner).toHaveTextContent("Blocked");
    expect(banner).toHaveTextContent("Values exist in the data");
    expect(banner).toHaveTextContent("Closest: PortScan.");
    expect(banner).not.toHaveTextContent("known_values");
    // passed checks are not listed in the banner
    expect(banner).not.toHaveTextContent("Fields exist");
  });

  it("Raw output toggle appears only for parse failures", () => {
    const { unmount } = render(<StatusBanner result={parseFailedResult} />);
    expect(screen.getByText("Show raw model output")).toBeInTheDocument();
    expect(screen.getByText('{"reasoning": "Bot traffic maps to')).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Reading model output");
    unmount();

    // raw_output is present here too, but the failure is not a parse failure
    render(<StatusBanner result={executeFailedResult} />);
    expect(screen.queryByText("Show raw model output")).not.toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent("Running the query");
  });
});
