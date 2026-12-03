import { CircleCheckIcon, CircleMinusIcon, CircleXIcon, ShieldAlertIcon } from "lucide-react";
import type { ReactNode } from "react";

import type { GenerationResult } from "@/lib/api/client";
import { checkLabel, stageLabel } from "@/lib/labels";
import { cn } from "@/lib/utils";

const TONES = {
  ok: "border-emerald-600/30 bg-emerald-50 text-emerald-950 dark:border-emerald-400/30 dark:bg-emerald-950/40 dark:text-emerald-100",
  abstained: "border-border bg-muted/60 text-foreground",
  blocked:
    "border-amber-600/40 bg-amber-50 text-amber-950 dark:border-amber-400/30 dark:bg-amber-950/40 dark:text-amber-100",
  failed:
    "border-red-600/30 bg-red-50 text-red-950 dark:border-red-400/30 dark:bg-red-950/40 dark:text-red-100",
} as const;

const ICONS = {
  ok: CircleCheckIcon,
  abstained: CircleMinusIcon,
  blocked: ShieldAlertIcon,
  failed: CircleXIcon,
} as const;

const TITLES = { ok: "OK", abstained: "Abstained", blocked: "Blocked", failed: "Failed" } as const;

export function StatusBanner({ result }: { result: GenerationResult }) {
  const { status } = result;
  const Icon = ICONS[status];
  const failedChecks = result.checks.filter((c) => !c.passed);

  let body: ReactNode = null;
  if (status === "ok") {
    body =
      failedChecks.length > 0 ? (
        <p>The query ran, but some checks failed. See the checks below.</p>
      ) : (
        <p>The query passed every check and ran.</p>
      );
  } else if (status === "abstained") {
    body = <p>{result.ir?.abstain_reason ?? "The model gave no reason."}</p>;
  } else if (status === "blocked") {
    body = (
      <>
        <p>The query was stopped because these checks failed:</p>
        <ul className="mt-1 list-disc space-y-0.5 pl-5">
          {failedChecks.map((c, i) => (
            <li key={`${c.name}-${i}`}>
              <span className="font-medium">{checkLabel(c.name)}</span>: {c.detail}
            </li>
          ))}
        </ul>
      </>
    );
  } else {
    body = (
      <>
        <p>
          <span className="font-medium">Stage:</span> {stageLabel(result.stage)}
        </p>
        {result.error ? <p className="break-words">{result.error}</p> : null}
        {result.stage === "parse" && result.raw_output != null ? (
          <details className="mt-2">
            <summary className="cursor-pointer text-xs font-medium">Show raw model output</summary>
            <pre className="mt-2 max-h-80 overflow-auto rounded-md border bg-background p-3 font-mono text-xs whitespace-pre-wrap text-foreground">
              {result.raw_output}
            </pre>
          </details>
        ) : null}
      </>
    );
  }

  return (
    <div role="status" className={cn("flex gap-3 rounded-lg border px-4 py-3 text-sm", TONES[status])}>
      <Icon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="min-w-0 flex-1 space-y-1">
        <p className="font-semibold">{TITLES[status]}</p>
        {body}
      </div>
    </div>
  );
}
