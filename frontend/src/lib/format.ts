const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

/**
 * Human date range in UTC for a `[start, end)` span, e.g. "3–7 Jul 2017 (UTC)".
 * The end is exclusive, so the last day shown is `end - 1 ms`.
 */
export function formatSpan(span: readonly [string, string]): string {
  const start = new Date(span[0]);
  const last = new Date(new Date(span[1]).getTime() - 1);
  const d = (x: Date) => x.getUTCDate();
  const m = (x: Date) => MONTHS[x.getUTCMonth()];
  const y = (x: Date) => x.getUTCFullYear();
  let text: string;
  if (y(start) !== y(last)) {
    text = `${d(start)} ${m(start)} ${y(start)} – ${d(last)} ${m(last)} ${y(last)}`;
  } else if (start.getUTCMonth() !== last.getUTCMonth()) {
    text = `${d(start)} ${m(start)} – ${d(last)} ${m(last)} ${y(last)}`;
  } else if (d(start) !== d(last)) {
    text = `${d(start)}–${d(last)} ${m(last)} ${y(last)}`;
  } else {
    text = `${d(last)} ${m(last)} ${y(last)}`;
  }
  return `${text} (UTC)`;
}

/**
 * The span of the documents actually loaded, both ends inclusive, to the minute, e.g.
 * "7 Jul 2017 11:59–15:59 UTC" or "3 Jul 2017 11:00 – 7 Jul 2017 23:59 UTC".
 */
export function formatLoadedSpan(span: readonly [string, string]): string {
  const start = new Date(span[0]);
  const last = new Date(span[1]);
  const day = (x: Date) => `${x.getUTCDate()} ${MONTHS[x.getUTCMonth()]} ${x.getUTCFullYear()}`;
  const time = (x: Date) => x.toISOString().slice(11, 16);
  if (day(start) === day(last)) return `${day(start)} ${time(start)}–${time(last)} UTC`;
  return `${day(start)} ${time(start)} – ${day(last)} ${time(last)} UTC`;
}

export function formatCount(n: number): string {
  return n.toLocaleString("en-US");
}

export function formatMs(ms: number): string {
  if (ms > 0 && ms < 1) return "<1 ms";
  return `${formatCount(Math.round(ms))} ms`;
}

/** "$0.000123": six decimals, so sub-cent model costs stay visible. */
export function formatCost(usd: number): string {
  return `$${usd.toFixed(6)}`;
}

/** Table cell text. Numbers are shown as-is (ports and byte counts are not grouped). */
export function formatCell(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

/** UTC ISO 8601 without milliseconds, e.g. "2017-07-07T09:34:12Z". Non-dates pass through. */
export function formatTimestamp(value: unknown): string {
  if (typeof value !== "string" && typeof value !== "number") return formatCell(value);
  const t = new Date(value);
  if (Number.isNaN(t.getTime())) return String(value);
  return t.toISOString().replace(/\.\d{3}Z$/, "Z");
}
