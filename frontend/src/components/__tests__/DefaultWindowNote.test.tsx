import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { DefaultWindowNote } from "@/components/DefaultWindowNote";

import { blockedResult, cicIndex, okResult } from "./fixtures";

describe("DefaultWindowNote", () => {
  it("Default-window note appears only when flag set", () => {
    const { container, rerender } = render(
      <DefaultWindowNote result={okResult} dataSpan={cicIndex.data_span} />,
    );
    expect(okResult.default_window_applied).toBe(false);
    expect(container).toBeEmptyDOMElement();

    rerender(<DefaultWindowNote result={blockedResult} dataSpan={cicIndex.data_span} />);
    expect(
      screen.getByText("Default time window applied: 3–7 Jul 2017 (UTC)"),
    ).toBeInTheDocument();
  });

  it("derives the text from the data span, end exclusive", () => {
    render(
      <DefaultWindowNote
        result={blockedResult}
        dataSpan={["2020-01-30T00:00:00Z", "2020-02-02T00:00:00Z"]}
      />,
    );
    expect(
      screen.getByText("Default time window applied: 30 Jan – 1 Feb 2020 (UTC)"),
    ).toBeInTheDocument();
  });
});
