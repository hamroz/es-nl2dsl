import type { GenerationResult } from "@/lib/api/client";
import { formatCost, formatCount, formatMs } from "@/lib/format";

/** Run metadata. A field the backend did not produce (null, or a zero timing) is hidden. */
export function RunFooter({ result }: { result: GenerationResult }) {
  const { llm, timings } = result;
  const fields: [string, string][] = [];

  const model =
    llm?.model && llm.model !== result.model_id ? `${result.model_id} (${llm.model})` : result.model_id;
  fields.push(["Model", model]);
  if (llm?.provider) fields.push(["Provider", llm.provider]);
  if (timings.llm_ms > 0) fields.push(["LLM time", formatMs(timings.llm_ms)]);
  if (timings.total_ms > 0) fields.push(["Total time", formatMs(timings.total_ms)]);
  if (llm?.usage) {
    const u = llm.usage;
    let tokens = `${formatCount(u.prompt_tokens)} in / ${formatCount(u.completion_tokens)} out`;
    if (u.reasoning_tokens != null) tokens += ` (${formatCount(u.reasoning_tokens)} reasoning)`;
    fields.push(["Tokens", tokens]);
  }
  if (llm?.cost_usd != null) fields.push(["Cost", formatCost(llm.cost_usd)]);

  return (
    <section aria-label="Run details" className="border-t pt-3">
      <dl className="flex flex-wrap gap-x-6 gap-y-1 text-xs">
        {fields.map(([label, value]) => (
          <div key={label} className="flex gap-1.5">
            <dt className="text-muted-foreground">{label}</dt>
            <dd className="font-mono">{value}</dd>
          </div>
        ))}
      </dl>
    </section>
  );
}
