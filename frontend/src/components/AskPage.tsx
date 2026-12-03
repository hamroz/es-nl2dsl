"use client";

import { CircleAlertIcon } from "lucide-react";
import { useCallback, useEffect, useState, type ReactNode } from "react";

import { AskForm } from "@/components/AskForm";
import { ResultView } from "@/components/ResultView";
import { Button } from "@/components/ui/button";
import { askQuestion, loadOptions, type AskInput, type Options, type Outcome } from "@/lib/api/ask";
import type { GenerationResult } from "@/lib/api/client";

function InlineError({ message, children }: { message: string; children?: ReactNode }) {
  return (
    <div
      role="alert"
      className="flex items-start gap-2 rounded-lg border border-red-600/30 bg-red-50 px-3 py-2 text-sm text-red-950 dark:border-red-400/30 dark:bg-red-950/40 dark:text-red-100"
    >
      <CircleAlertIcon aria-hidden className="mt-0.5 size-4 shrink-0" />
      <div className="flex-1">
        <span className="font-semibold">Error: </span>
        {message}
      </div>
      {children}
    </div>
  );
}

export function AskPage() {
  const [options, setOptions] = useState<Options | null>(null);
  const [optionsError, setOptionsError] = useState<string | null>(null);
  const [running, setRunning] = useState(false);
  const [result, setResult] = useState<GenerationResult | null>(null);
  const [askError, setAskError] = useState<string | null>(null);

  const applyOptions = useCallback((out: Outcome<Options>) => {
    if (out.kind === "result") {
      setOptions(out.result);
      setOptionsError(null);
    } else {
      setOptionsError(out.message);
    }
  }, []);

  useEffect(() => {
    let cancelled = false;
    void loadOptions().then((out) => {
      if (!cancelled) applyOptions(out);
    });
    return () => {
      cancelled = true;
    };
  }, [applyOptions]);

  const load = () => void loadOptions().then(applyOptions);

  async function ask(req: AskInput) {
    setRunning(true);
    setAskError(null);
    try {
      const out = await askQuestion(req);
      if (out.kind === "result") {
        setResult(out.result);
      } else {
        setResult(null);
        setAskError(out.message);
      }
    } catch (e) {
      console.error("ask failed", e);
      setResult(null);
      setAskError("Something went wrong in the web app. See the browser console for details.");
    } finally {
      setRunning(false);
    }
  }

  const dataSpan = result ? options?.indices.find((i) => i.name === result.index)?.data_span : undefined;

  return (
    <div className="mx-auto w-full max-w-6xl space-y-6 px-6 py-6">
      <header>
        <h1 className="text-lg font-semibold">Ask</h1>
        <p className="text-sm text-muted-foreground">
          Ask a question in plain English. It is turned into an Elasticsearch query, checked, and
          run read-only.
        </p>
      </header>

      {options ? (
        options.indices.length === 0 || options.models.length === 0 ? (
          <InlineError
            message={
              options.indices.length === 0
                ? "The API reports no indices."
                : "The API reports no models."
            }
          />
        ) : (
          <AskForm
            indices={options.indices}
            models={options.models}
            running={running}
            onSubmit={ask}
          />
        )
      ) : optionsError ? (
        <InlineError message={optionsError}>
          <Button variant="outline" size="xs" onClick={load}>
            Retry
          </Button>
        </InlineError>
      ) : (
        <p className="text-sm text-muted-foreground">Loading indices and models…</p>
      )}

      {askError ? <InlineError message={askError} /> : null}
      {result ? <ResultView result={result} dataSpan={dataSpan} /> : null}
    </div>
  );
}
