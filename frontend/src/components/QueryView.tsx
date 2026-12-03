"use client";

import { CheckIcon, CopyIcon } from "lucide-react";
import { useId, useState } from "react";

import { SectionHeading } from "@/components/SectionHeading";
import { Button } from "@/components/ui/button";

/** The compiled Elasticsearch query, read-only. Editing and re-running come in M2. */
export function QueryView({ query }: { query: Record<string, unknown> | null | undefined }) {
  const id = useId();
  const [copied, setCopied] = useState(false);
  if (!query) return null;
  const text = JSON.stringify(query, null, 2);

  async function copy() {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      setTimeout(() => setCopied(false), 1500);
    } catch {
      setCopied(false);
    }
  }

  return (
    <section aria-labelledby={id} className="space-y-2">
      <div className="flex items-center justify-between">
        <SectionHeading id={id}>Elasticsearch query</SectionHeading>
        <Button variant="ghost" size="xs" onClick={copy} aria-live="polite">
          {copied ? <CheckIcon aria-hidden /> : <CopyIcon aria-hidden />}
          {copied ? "Copied" : "Copy"}
        </Button>
      </div>
      <pre className="max-h-96 overflow-auto rounded-lg border bg-muted/40 p-3 font-mono text-xs leading-relaxed">
        {text}
      </pre>
    </section>
  );
}
