import { render, screen, within } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ResultsTable } from "@/components/ResultsTable";

import { okResult } from "./fixtures";

const execution = okResult.execution!;

describe("ResultsTable", () => {
  it("ResultsTable shows total and rows", () => {
    render(<ResultsTable execution={execution} />);

    expect(screen.getByText(/2 documents matched/)).toBeInTheDocument();
    const table = screen.getByRole("table");
    const headers = within(table)
      .getAllByRole("columnheader")
      .map((h) => h.textContent);
    expect(headers).toEqual([
      "@timestamp",
      "src_ip",
      "src_port",
      "dst_ip",
      "dst_port",
      "protocol",
      "bytes_out",
      "bytes_in",
      "attack_type",
    ]);
    const rows = within(table).getAllByRole("row").slice(1);
    expect(rows).toHaveLength(2);
    const first = within(rows[0]).getAllByRole("cell");
    // UTC ISO without milliseconds
    expect(first[0]).toHaveTextContent(/^2017-07-07T09:34:12Z$/);
    expect(first[1]).toHaveTextContent("192.168.10.15");
    expect(first[8]).toHaveTextContent("Bot");
    expect(first[2]).toHaveClass("text-right");
    expect(screen.queryByText(/Showing first/)).not.toBeInTheDocument();
  });

  it("says how many rows are shown when the page is smaller than the total", () => {
    render(<ResultsTable execution={{ ...execution, total: 1234 }} />);
    expect(screen.getByText("Showing first 2 of 1,234")).toBeInTheDocument();
  });

  it("says no documents matched when the total is zero", () => {
    render(<ResultsTable execution={{ ...execution, total: 0, hits: [] }} />);
    expect(screen.getByText("No documents matched.")).toBeInTheDocument();
    expect(screen.queryByRole("table")).not.toBeInTheDocument();
  });

  it("shows nothing when the query was not executed or was blocked", () => {
    const { container, rerender } = render(<ResultsTable execution={null} />);
    expect(container).toBeEmptyDOMElement();
    rerender(<ResultsTable execution={{ ...execution, blocked: true, hits: [] }} />);
    expect(container).toBeEmptyDOMElement();
  });
});
