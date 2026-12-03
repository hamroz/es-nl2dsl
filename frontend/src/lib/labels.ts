/** Plain-word names for guardrail checks and pipeline stages. The only place these live. */

const CHECK_LABELS: Record<string, string> = {
  fields_known: "Fields exist",
  field_types: "Values fit field types",
  known_values: "Values exist in the data",
  time_window_present: "Time window set",
  time_window_valid: "Time window valid",
  time_window_max: "Time window within limit",
  time_window_overlaps_data: "Time window overlaps the data",
  size_cap: "Result size within limit",
  hit_count_cap: "Match count within limit",
  search_timeout: "Search finished in time",
};

/** Plain-word check name; an unknown name falls back to the raw name. */
export function checkLabel(name: string): string {
  return CHECK_LABELS[name] ?? name;
}

const STAGE_LABELS: Record<string, string> = {
  llm: "Model call",
  parse: "Reading model output",
  policy: "Checking the query",
  execute: "Running the query",
  internal: "Internal error",
};

/** `null` means the run failed before the model was called (loading the index profile). */
export function stageLabel(stage: string | null | undefined): string {
  if (stage == null) return "Setup";
  return STAGE_LABELS[stage] ?? stage;
}
