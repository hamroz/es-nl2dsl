import { ChecksList } from "@/components/ChecksList";
import { DefaultWindowNote } from "@/components/DefaultWindowNote";
import { QueryView } from "@/components/QueryView";
import { ResultsTable } from "@/components/ResultsTable";
import { RunFooter } from "@/components/RunFooter";
import { StatusBanner } from "@/components/StatusBanner";
import type { GenerationResult } from "@/lib/api/client";

export function ResultView({
  result,
  dataSpan,
}: {
  result: GenerationResult;
  dataSpan: readonly [string, string] | undefined;
}) {
  return (
    <div className="space-y-5">
      <div className="space-y-2">
        <StatusBanner result={result} />
        <DefaultWindowNote result={result} dataSpan={dataSpan} />
      </div>
      <QueryView query={result.es_query} />
      <ChecksList checks={result.checks} />
      <ResultsTable execution={result.execution} />
      <RunFooter result={result} />
    </div>
  );
}
