import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import { ChecksList } from "@/components/ChecksList";

import { blockedResult } from "./fixtures";

describe("ChecksList", () => {
  it("ChecksList renders failed check detail", () => {
    render(<ChecksList checks={blockedResult.checks} />);

    const failed = screen.getByRole("listitem", { name: /Values exist in the data/ });
    expect(failed).toHaveTextContent("Failed");
    expect(failed).toHaveTextContent("attack_type: 'Port Scan' is not in the data. Closest: PortScan.");

    const passed = screen.getByRole("listitem", { name: /Fields exist/ });
    expect(passed).toHaveTextContent("Passed");
    expect(passed).toHaveTextContent("All fields exist.");
  });

  it("falls back to the raw name for an unknown check", () => {
    render(<ChecksList checks={[{ name: "brand_new_check", passed: true, detail: "fine" }]} />);
    expect(screen.getByText("brand_new_check")).toBeInTheDocument();
  });

  it("renders nothing without checks", () => {
    const { container } = render(<ChecksList checks={[]} />);
    expect(container).toBeEmptyDOMElement();
  });

  it("lets long unbroken details wrap instead of overflowing", () => {
    const long = "x".repeat(300);
    render(<ChecksList checks={[{ name: "known_values", passed: false, detail: long }]} />);
    expect(screen.getByText(long)).toHaveClass("min-w-0", "wrap-anywhere");
  });
});
