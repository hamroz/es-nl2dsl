"use client";

import { Select as SelectPrimitive } from "@base-ui/react/select";
import { Loader2Icon } from "lucide-react";
import { useId, useState, type FormEvent, type KeyboardEvent } from "react";

import { Button } from "@/components/ui/button";
import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { Textarea } from "@/components/ui/textarea";
import type { AskInput } from "@/lib/api/ask";
import type { IndexSummary, ModelSummary } from "@/lib/api/client";
import { formatCount, formatLoadedSpan, formatSpan } from "@/lib/format";

const labelClass = "text-xs font-medium text-muted-foreground";

export function AskForm({
  indices,
  models,
  running,
  onSubmit,
}: {
  indices: IndexSummary[];
  models: ModelSummary[];
  running: boolean;
  onSubmit: (req: AskInput) => void;
}) {
  const questionId = useId();
  const [index, setIndex] = useState(indices[0]?.name ?? "");
  const [model, setModel] = useState(models[0]?.id ?? "");
  const [question, setQuestion] = useState("");

  const selected = indices.find((i) => i.name === index);
  // What is actually in the index, not the configured span (that one only sets the default
  // time window, which the result view describes when it is applied).
  const spanText = !selected
    ? ""
    : selected.loaded_span
      ? `data loaded: ${formatLoadedSpan(selected.loaded_span)}`
      : selected.doc_count === 0
        ? "no data loaded yet"
        : `configured span: ${formatSpan(selected.data_span)}`;
  const canSubmit = !running && question.trim() !== "" && index !== "" && model !== "";

  function submit() {
    if (canSubmit) onSubmit({ question: question.trim(), index, model_id: model });
  }

  function handleSubmit(e: FormEvent) {
    e.preventDefault();
    submit();
  }

  function handleKeyDown(e: KeyboardEvent<HTMLTextAreaElement>) {
    // ⌘⏎ on Mac, Ctrl+Enter elsewhere
    if (e.key === "Enter" && (e.metaKey || e.ctrlKey)) {
      e.preventDefault();
      submit();
    }
  }

  return (
    <form onSubmit={handleSubmit} className="space-y-3">
      <div className="flex flex-wrap gap-3">
        <Select
          value={index}
          onValueChange={(v) => setIndex(String(v ?? ""))}
          items={indices.map((i) => ({ value: i.name, label: i.name }))}
        >
          <div className="flex flex-col gap-1">
            <SelectPrimitive.Label className={labelClass}>Index</SelectPrimitive.Label>
            <SelectTrigger className="min-w-56">
              <SelectValue />
            </SelectTrigger>
          </div>
          <SelectContent>
            {indices.map((i) => (
              <SelectItem key={i.name} value={i.name}>
                {i.name}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
        <Select
          value={model}
          onValueChange={(v) => setModel(String(v ?? ""))}
          items={models.map((m) => ({ value: m.id, label: m.id }))}
        >
          <div className="flex flex-col gap-1">
            <SelectPrimitive.Label className={labelClass}>Model</SelectPrimitive.Label>
            <SelectTrigger className="min-w-56">
              <SelectValue />
            </SelectTrigger>
          </div>
          {/* The list may grow wider than the trigger so full model names stay readable;
              the trigger itself shows just the id (from `items`). */}
          <SelectContent
            alignItemWithTrigger={false}
            align="start"
            className="w-auto max-w-[min(36rem,var(--available-width))] min-w-(--anchor-width)"
          >
            {models.map((m) => (
              <SelectItem
                key={m.id}
                value={m.id}
                title={m.model !== m.id ? `${m.id}: ${m.model}` : m.id}
              >
                {m.id}
                {m.model !== m.id ? <span className="text-muted-foreground">{m.model}</span> : null}
              </SelectItem>
            ))}
          </SelectContent>
        </Select>
      </div>
      {selected ? (
        <p className="text-xs text-muted-foreground">
          {selected.description} · {formatCount(selected.doc_count)} documents · {spanText}
        </p>
      ) : null}
      <div className="flex flex-col gap-1">
        <label htmlFor={questionId} className={labelClass}>
          Question
        </label>
        <Textarea
          id={questionId}
          value={question}
          onChange={(e) => setQuestion(e.target.value)}
          onKeyDown={handleKeyDown}
          maxLength={2000}
          rows={3}
          placeholder="e.g. Show bot traffic on Friday morning"
          className="resize-y"
        />
      </div>
      <div className="flex items-center gap-3">
        <Button type="submit" disabled={!canSubmit}>
          {running ? <Loader2Icon aria-hidden className="animate-spin" /> : null}
          {running ? "Running…" : "Ask"}
        </Button>
        <span className="text-xs text-muted-foreground">⌘⏎ or Ctrl+Enter</span>
      </div>
    </form>
  );
}
