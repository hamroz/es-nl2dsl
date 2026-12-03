import { ClockIcon } from "lucide-react";

import type { GenerationResult } from "@/lib/api/client";
import { formatSpan } from "@/lib/format";

/**
 * Shown when the backend filled in a missing time window from the index's data span.
 * The text comes from `data_span` (from `/indices`), never hardcoded dates.
 */
export function DefaultWindowNote({
  result,
  dataSpan,
}: {
  result: GenerationResult;
  dataSpan: readonly [string, string] | undefined;
}) {
  if (!result.default_window_applied || !dataSpan) return null;

  // If the model gave one bound and only the other was filled in, say so.
  const tr = result.ir?.time_range;
  const same = (a: string | null | undefined, b: string) =>
    a != null && new Date(a).getTime() === new Date(b).getTime();
  const startFilled = !tr || same(tr.gte, dataSpan[0]);
  const endFilled = !tr || same(tr.lte, dataSpan[1]);
  const span = formatSpan(dataSpan);
  let text = `Default time window applied: ${span}`;
  if (startFilled !== endFilled) {
    const bound = startFilled ? "start" : "end";
    text = `Default time window applied: the missing ${bound} was taken from the data span, ${span}`;
  }

  return (
    <p className="flex items-center gap-2 text-xs text-muted-foreground">
      <ClockIcon aria-hidden className="size-3.5" />
      <span>{text}</span>
    </p>
  );
}
