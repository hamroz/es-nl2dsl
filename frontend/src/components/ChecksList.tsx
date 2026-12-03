import { CheckIcon, XIcon } from "lucide-react";
import { useId } from "react";

import { SectionHeading } from "@/components/SectionHeading";
import type { Check } from "@/lib/api/client";
import { checkLabel } from "@/lib/labels";

export function ChecksList({ checks }: { checks: Check[] }) {
  const id = useId();
  if (checks.length === 0) return null;
  return (
    <section aria-labelledby={`${id}-h`} className="space-y-2">
      <SectionHeading id={`${id}-h`}>Checks</SectionHeading>
      <ul className="divide-y rounded-lg border text-sm">
        {checks.map((c, i) => (
          <li
            key={`${c.name}-${i}`}
            aria-labelledby={`${id}-${i}`}
            className="flex items-start gap-2 px-3 py-1.5"
          >
            {c.passed ? (
              <CheckIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-emerald-600 dark:text-emerald-400" />
            ) : (
              <XIcon aria-hidden className="mt-0.5 size-4 shrink-0 text-red-600 dark:text-red-400" />
            )}
            <span className="sr-only">{c.passed ? "Passed" : "Failed"}</span>
            <span id={`${id}-${i}`} className="w-56 shrink-0 font-medium">
              {checkLabel(c.name)}
            </span>
            <span className="min-w-0 flex-1 wrap-anywhere text-muted-foreground">{c.detail}</span>
          </li>
        ))}
      </ul>
    </section>
  );
}
