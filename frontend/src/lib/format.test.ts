import { describe, expect, it } from "vitest";

import { formatCost, formatLoadedSpan, formatMs, formatSpan, formatTimestamp } from "@/lib/format";

describe("format", () => {
  it("formats the CIC data span with an exclusive end", () => {
    expect(formatSpan(["2017-07-03T11:00:00Z", "2017-07-08T00:00:00Z"])).toBe("3–7 Jul 2017 (UTC)");
  });

  it("formats spans across years and within one day", () => {
    expect(formatSpan(["2019-12-30T00:00:00Z", "2020-01-02T00:00:00Z"])).toBe(
      "30 Dec 2019 – 1 Jan 2020 (UTC)",
    );
    expect(formatSpan(["2020-03-04T00:00:00Z", "2020-03-05T00:00:00Z"])).toBe("4 Mar 2020 (UTC)");
  });

  it("formats the loaded span inclusively, to the minute", () => {
    expect(formatLoadedSpan(["2017-07-07T11:59:10Z", "2017-07-07T15:59:50Z"])).toBe(
      "7 Jul 2017 11:59–15:59 UTC",
    );
    expect(formatLoadedSpan(["2017-07-03T11:00:00Z", "2017-07-07T23:59:00Z"])).toBe(
      "3 Jul 2017 11:00 – 7 Jul 2017 23:59 UTC",
    );
  });

  it("shows timings under a millisecond as <1 ms", () => {
    expect(formatMs(0.16)).toBe("<1 ms");
    expect(formatMs(1432.6)).toBe("1,433 ms");
  });

  it("formats cost with six decimals", () => {
    expect(formatCost(0.000123)).toBe("$0.000123");
  });

  it("normalises timestamps to UTC ISO without milliseconds", () => {
    expect(formatTimestamp("2017-07-07T12:34:00+00:00")).toBe("2017-07-07T12:34:00Z");
    expect(formatTimestamp("2017-07-07T09:34:12.123Z")).toBe("2017-07-07T09:34:12Z");
    expect(formatTimestamp("not a date")).toBe("not a date");
  });
});
