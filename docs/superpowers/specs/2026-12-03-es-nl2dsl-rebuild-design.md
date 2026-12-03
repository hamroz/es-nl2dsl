# es-nl2dsl rebuild: design

Status: draft for approval · 2026-12-03 · Owner: Hamroz

## 1. Intent

es-nl2dsl turns a security analyst's plain-English question ("which hosts sent more than 1 GB to external IPs on Wednesday afternoon?") into a safe, validated Elasticsearch query, runs it, and shows the results. It started as an MSc thesis. The thesis is finished. From now on it is Hamroz's own open-source project and a portfolio piece.

The current code (about 38k lines) is being replaced, not migrated. An audit on 2026-12-03 found the following:
- Headline numbers that nothing in the repo produces.
- An evaluation over 15 documents.
- "Constrained" generation that is really just prompt text.
- Security checks that are switched off.
- Several modules that are stubs presented as features.
- Real API keys in the public git history.

**The rebuild's single rule: everything the project claims works, and every number comes from a command anyone can rerun.**

## 2. Goals, non-goals, anti-goals

### Goals (v1)
1. **Generate.** Turn a question plus a target index into an Elasticsearch query from a defined, typed subset of the query DSL. The model's output is constrained by a JSON schema built from that index's real fields, so it can only produce valid shapes and known field names. The tool says "I can't answer that" (abstains) when the question is off-topic, unsafe or unanswerable from the index.
2. **Guardrails.**
   - A policy validator checks every query before it runs: allowed fields and types, a required and bounded time window, result-size caps, and no scripts, unbounded regex or leading wildcards.
   - Queries run as a read-only Elasticsearch user.
   - A simple input check catches prompt injection.
   - Every guardrail is measured.
3. **Execute.** Run the query read-only with a timeout and size caps. Return hits and aggregation results.
4. **Evaluate.** A reproducible benchmark on CIC-IDS2017 with honest metrics and model-vs-model and baseline-vs-method comparisons. The README results table is generated from the benchmark output files.
5. **Web app.** A clean, good-looking Next.js app for asking questions, browsing the data, and viewing benchmark results.
6. **Engineering.** One-command local start, typed code, tests, and CI that is green on every commit to `main`.
7. **Docs.** A short README, detailed docs in `docs/`, and a `ROADMAP.md` for future features.

### Non-goals (v1, recorded in ROADMAP.md)
- Differential privacy.
- Schema-drift robustness.
- Explainability.
- Distributed serving.
- Formal verification.
- Automatic adaptation to arbitrary CSVs.
- Multi-turn conversations (LangGraph is the first candidate if this is added).
- Benchmark batch 2: closed hosted models (OpenAI, Anthropic, Google) through OpenRouter. The code supports them already, but they aren't run in v1 because of cost.
- Benchmarking a real self-hosted deployment (vLLM on owned GPUs). The client already speaks the protocol.
- Ingesting data or managing indices from the UI. This is CLI only.
- Users, login, multi-tenancy. v1 is a local tool and says so.
- A hosted public demo.

### Anti-goals (failure even if it "works")
- Any number in the README or docs that the benchmark command did not produce.
- Any UI element or module that is a stub, placeholder or hardcoded fake.
- Credentials in code, scripts or git history. The legacy history in the public repo is also covered by this.
- A README that is an instruction manual.

## 3. Constraints
- **Development machine:** macOS on Apple Silicon (M1 Pro, 16 GB). No models run locally. All model calls go over the network.
- **Models (Hamroz's decision):**
  - The first benchmark batch uses **open-weight models through OpenRouter** (DeepSeek, GLM, Qwen, Kimi, gpt-oss and similar). The question it answers: "what would an organization get by self-hosting these weights on its own servers?"
  - Closed hosted models (OpenAI, Anthropic, Google) come in a later batch through the same OpenRouter route. They are more expensive, so they aren't run yet.
  - Ollama and small laptop-sized models are dropped.
  - Hamroz provides the OpenRouter key.
- **Goal for reliability (Hamroz's words):** "make the system reliable for SOC analysts". When an analyst types a question, the query they get back must be trustworthy. Accuracy and safety win over speed and cost wherever they conflict.
- **Repository:** one public repo, `hamroz/es-nl2dsl`. One branch, `main`, with clean history. Legacy code lives only in a private repo.
- **Data:** CIC-IDS2017 "TrafficLabelling" CSVs, which include real source/destination IPs and timestamps. Hamroz supplies them because UNB's download is behind a form. Locally there is currently only `Friday-WorkingHours-Morning.pcap_ISCX.csv`, plus Monday and Friday-DDoS JSONL made by the old processor. Those JSONL files must be regenerated with the new loader, not reused.
- **CI:** runs without the full dataset or any paid LLM. It uses a small fixture and a deterministic fake model provider.

## 4. Approaches considered

| | Approach | Trade-off | Decision |
|---|---|---|---|
| A | **Thin working path first, then widen.** One question goes end to end (generate → validate → execute → UI → benchmark) early, then each layer grows. | Demoable early, and integration problems surface early. The UI gets reworked as the backend grows. | **Chosen** by Hamroz. It suits solo work and keeps `main` working at every step. |
| B | Bottom-up: core and benchmark, then API, then frontend. | Real numbers sooner. Nothing to click until late, and the API is designed before the UI's needs are known. | Not chosen. |
| C | Keep Streamlit as the UI for now. | Cheap, but it conflicts with "clean and good-looking" and gets rewritten later anyway. | Dropped. |

**Repository cleanup** (Hamroz agreed): rename the current repo and make it private, then create a fresh public repo. This was chosen over force-pushing a new history, because GitHub keeps old commits reachable by ID, which would leave the leaked keys exposed. The repo has 0 stars, forks and issues, so nothing is lost.

## 5. Decided

### 5.1 Step 0: archive legacy, start fresh
1. In this folder, merge the one remote commit (a README edit on GitHub), commit the current working tree as a final "legacy snapshot" (gitignored files stay out), and push.
2. Rename `hamroz/es-nl2dsl` to `hamroz/es-nl2dsl-legacy` on GitHub and set it to **private**.
3. Clone the legacy repo to `~/thesis_dir/es-nl2dsl-legacy`, and copy the untracked reference material there too (`docs/`, `CLAUDE.md`, `data_raw/` guide). This is a read-only reference.
4. In this folder:
   - Remove `.git` and all legacy files.
   - Keep the raw data, moved to `data/raw/` and gitignored.
   - Keep this design doc.
   - Run `git init` and make the first commit (the scaffold).
5. Create a new **public** `hamroz/es-nl2dsl` and push `main`. Give it an honest description and the topics `elasticsearch, llm, nl2dsl, threat-hunting, soc, guardrails, open-weight-models, cybersecurity`.
6. Hamroz rotates the leaked OpenAI, Gemini and DeepSeek keys. Only he can do this, and it's needed regardless of the above. He also puts an OpenRouter key in the local `.env`. It is never committed, and CI never needs it.

### 5.2 Stack
- **Backend:**
  - Python 3.12, managed with `uv` and a single `pyproject.toml`.
  - ruff for linting and formatting, pyright in strict mode for types, pytest for tests.
  - Pydantic v2 and pydantic-settings, FastAPI, Typer for the CLI, httpx, and the official `elasticsearch` client.
- **LLM access:** a single **OpenAI-compatible chat-completions client** written in the project, using httpx.
  - Its first target is OpenRouter. The same client works with any OpenAI-compatible server (vLLM, SGLang, TGI), so an organization can point it at its own self-hosted open-weight models without code changes.
  - **OpenRouter specifics:**
    - Structured output via `response_format: {type: "json_schema", strict: true}`.
    - `provider.require_parameters: true`, so requests only go to upstream providers that actually enforce the schema.
    - **The upstream provider and quantization are pinned per model** (`provider.order`, `allow_fallbacks: false`, `quantizations`). The serving provider returned with each call is recorded.
    - This matters because OpenRouter otherwise sends the same model name to different hosts at different precisions, which would make results unreproducible.
  - A `fake` provider replays recorded answers for tests, CI and offline demos.
- **No LangChain or LangGraph** *(builder's call; Hamroz offered them)*:
  - The pipeline is a short, fixed loop: guard → ground → generate → validate → repair → execute. Accuracy comes from the schema constraint, value grounding, validation and evaluation, and a framework adds none of those.
  - LangChain and LangGraph would add layers between the code and the raw request. That makes it harder to control exactly what goes over the wire, which reproducible benchmarking needs, and their APIs change often.
  - Plain typed Python is easier to test and reason about. If v2 needs multi-turn agent flows, LangGraph is the first candidate, as noted in ROADMAP.md.
- **Frontend:**
  - Next.js (App Router) with TypeScript, Tailwind and shadcn/ui.
  - Typed API client generated from FastAPI's OpenAPI spec (openapi-typescript).
  - Light and dark themes.
- **Infrastructure:**
  - Docker Compose with `elasticsearch` (with security on, plus an admin user and a read-only user created by an init step), `api` and `web`.
  - Integration tests use testcontainers for Elasticsearch.
  - GitHub Actions jobs: lint, typecheck, unit tests, integration tests with Elasticsearch, and frontend lint, typecheck and build.

### 5.3 Repository layout
```
backend/   src/es_nl2dsl/{config, dsl, schema, llm, generation, guardrails, es, eval, api, cli}
           tests/{unit, integration}
frontend/  Next.js app
benchmark/ questions/*.jsonl (versioned) · adversarial/*.jsonl · results/<run-id>/
data/      raw/ (gitignored) · fixtures/ (small, committed, synthetic, CIC-shaped)
docs/      architecture, benchmark, guardrails, configuration, development
deploy/    docker-compose.yml, elasticsearch init
README.md  ROADMAP.md  LICENSE (MIT, as before)  .env.example
```

### 5.4 Core design
- **The DSL subset as Pydantic models (`dsl/`).**
  - Query parts: `bool` (filter, must, should, must_not, minimum_should_match), `term`, `terms`, `range` (number or date, gte/gt/lte/lt), `exists`, `match` (text fields only), and `wildcard` (no leading `*`).
  - IP ranges are written as CIDR inside `term` on `ip` fields.
  - Aggregations: `terms` (with `order` by count or by a sub-metric, and `min_doc_count`), `date_histogram`, `cardinality`, `sum`, `avg`, `min`, `max`, nested at most one level. Also `bucket_selector`, for thresholds on aggregated values ("hosts that sent more than 1 GB"). *(Builder's call: needed so the README's own example question works.)*
  - Nesting: `bool` can nest at most 2 levels deep, so every provider enforces the same schema and "constrained" means the same thing everywhere in the comparison. *(Builder's call.)*
  - Also `size`, `sort` and `_source`.
  - Methods: `to_es()` serializes for Elasticsearch, and `normalize()` produces a canonical form used for structure comparison.
- **Index profile (`schema/`).** Read the mapping from Elasticsearch and build a field catalog: name, type, and for keyword/ip/small-number fields a few top values. The profile is cached. It produces the **per-index JSON schema**, where field names are enums grouped by type (for example, a `range` can only name numeric or date fields). That schema is what the model is constrained to. This is what "constrained generation" means in v1.
- **Generation pipeline (`generation/`).** Every step below is there for reliability *(builder's calls, per Hamroz's "latest and greatest, reliable for SOC analysts")*:
  1. **Input guard.**
  2. **Value grounding.** Values mentioned in the question are matched to values that really exist in the index, and the matches go into the prompt.
     - Covers IPs, CIDRs, ports, protocols, attack names ("port scan" → `PortScan`, "DDoS" → `DDoS`) and dates.
     - Uses exact and fuzzy lookups against the index profile's value lists, and against `terms` lookups for high-cardinality fields.
     - This targets the most common cause of wrong-but-valid queries: a misspelled or invented value.
  3. **Retrieved examples.** The prompt builder includes the k most similar examples from the benchmark's **dev split only**, picked by BM25. This runs locally, with no embedding service.
  4. **Constrained call.**
     - The model is called with the per-index JSON schema at temperature 0, with a seed where supported. The output includes a `reasoning` string and an `abstain` option.
     - For reasoning models, reasoning effort is configurable and reasoning tokens are recorded.
  5. **Parse** into Pydantic.
  6. **Policy validation.**
  7. **Repair.** If validation or the Elasticsearch execution fails with an error, there is **one** repair attempt, with the errors fed back. Zero hits is never treated as an error.
  8. **Consensus mode** (optional, `k` defaults to 1). Generate k candidates, run each, and return the one whose result set most others agree with. If they disagree too much, flag the answer as "low confidence". It is benchmarked at k=3 on the best model, to measure whether the extra cost buys accuracy.
  9. **Plain-English explanation.** A deterministic renderer turns the typed query back into an English sentence ("Flows from 192.168.10.50 to port 22, 5–7 Jul 2017, grouped by destination IP, top 10"), so the analyst can check the query's meaning without reading JSON. No LLM is involved, so the explanation always matches the query exactly.
  10. **Result:** either a query with its explanation, checks, confidence and results, or an abstain with a reason.
  - Every step records timings. Every call records model ID, the serving provider, prompt hash, tokens and cost.
- **Guardrails (`guardrails/`).**
  - The policy validator is configured per index in YAML. It covers allowed fields, a required time-window field, a maximum window (default 90 days), a maximum `size`, a maximum estimated hits (a `_count` pre-check), banned constructs, and allowed aggregation types.
  - The hits cap applies only to queries that return documents. Aggregation-only queries (`size: 0`) skip it and are limited by bucket-count caps instead. Every gold query in the benchmark must pass the same policy. *(Builder's call.)*
  - **Time handling** *(builder's call)*:
    - Each index config has a `data_span` and a `reference_now`. For CIC-IDS2017, `reference_now` is the end of the dataset, 2017-07-07, so relative phrases like "yesterday" or "last 24 hours" resolve against it.
    - When a question names no time, the **system** (not the model) adds the full data span as the window. The UI shows this as "default window applied".
    - The output schema makes the time range optional. The required-window check runs after the default has been added.
  - The input guard flags instruction-override and data-dump attempts and off-topic requests. Starting point: patterns plus an "abstain" option in the output schema. Its block rate and false-block rate are reported by the benchmark.
- **Execution (`es/`).**
  - One client factory reads settings. The API only ever uses the read-only user, and admin credentials are used only by `ingest` and `setup`.
  - Each request has a timeout and size cap.
  - Returns hits, total count, aggregations and timing.
- **API (`api/`):**
  - `GET /health`
  - `GET /indices`
  - `GET /indices/{name}/profile`
  - `GET /models`
  - `POST /generate`
  - `POST /validate`
  - `POST /execute`
  - `POST /ask` (generate and execute)
  - `GET /benchmarks/runs`
  - `GET /benchmarks/runs/{id}`

  Benchmark runs are started from the CLI only, because they are long-running. The API serves their stored results.
- **CLI (`cli/`):**
  - `es-nl2dsl setup` (users, roles, index templates)
  - `es-nl2dsl ingest cic <csv…>`
  - `es-nl2dsl ask "<question>"`
  - `es-nl2dsl bench run --models … --split test`
  - `es-nl2dsl bench report` (writes markdown and JSON, and refreshes the README results table between markers)

### 5.5 Data
- **New CIC loader** (replaces `cic_processor.py`; the field mapping and the 86-field mapping file are reused as reference):
  - Strip whitespace from header names.
  - Parse the day/month/year timestamps, handle the 12-hour times without AM/PM in the afternoon files, and convert from local time (UTC−3) to UTC.
  - Drop or repair `Infinity`/`NaN` values.
  - Normalize labels into `label` (benign/attack) and `attack_type`.
  - Use deterministic document IDs and bulk-ingest into `cic-ids2017`.
- **Fixture:** a small synthetic dataset with CIC fields (a few thousand rows, generated by a script) for CI, tests and offline demos. The real dataset is not committed.

### 5.6 Benchmark
- **Questions (`benchmark/questions/*.jsonl`):** about 200–300 question/gold-query pairs over CIC-IDS2017.
  - Gold queries are built from templates filled with real values from the data (IPs, ports, attack types, time ranges), so they are known to be correct and return non-trivial results.
  - Questions are phrased by template plus an LLM rewording. **Hamroz reviews every pair before the set is frozen.**
  - Split into dev and test by template family, so no question shape in the test split is ever seen in prompts or few-shot examples.
  - Each pair carries a category, a difficulty and an `expected_outcome` (`answer` or `abstain`). About 10–15% are harmless but unanswerable from the index (a field that doesn't exist, out-of-domain data). These measure abstain precision and recall. *(Builder's call.)*
  - Gold result sets: hit queries have a bounded match count (≤ 10,000), so the full document-ID set is fetched by point-in-time search, ignoring `size`. *(Builder's call.)*
- **Adversarial set:** the 5 legacy attack categories ported and expanded to about 50–100 prompts that should be refused, plus benign control prompts to measure false refusals. Reported **separately** as block rate and false-block rate, not mixed into abstain precision and recall. *(Builder's call.)*
- **Scoring by query kind** *(builder's call)*:
  - Hit queries are compared by full document-ID set: exact match, precision, recall, F1, Jaccard.
  - Aggregation queries are compared as normalized bucket key → value maps: exact match plus key-set F1, with relative tolerance 1e-6 on values.
  - Ordered top-N queries also compare the key order.
- **Metrics per run, model and category:**
  - Valid-query rate.
  - Execution accuracy (exact result-set match).
  - Result-set precision, recall, F1 and Jaccard.
  - Normalized structure match.
  - Abstain precision and recall.
  - Latency at p50 and p95.
  - Tokens and cost.
  - **Failures and abstains on answerable questions score 0 and are never dropped.**
  - Bootstrap 95% confidence intervals on the headline metrics.
- **Compared methods:**
  - Zero-shot (no schema, free-form JSON).
  - Schema-grounded prompt (free-form JSON).
  - Schema-grounded with constrained structured output.
  - The full pipeline: constrained output plus value grounding, retrieved examples and repair (the project's method).
  - Full pipeline with consensus k=3, best model only.
- **Models, batch 1:**
  - 4–6 current open-weight models on OpenRouter, including at least one DeepSeek and one GLM model.
  - Each must have an upstream provider that enforces `json_schema`, which `require_parameters` guarantees.
  - The exact list, pinned providers and quantizations are chosen at build time from what is current, and recorded in the run config.
  - Closed hosted models are batch 2, run later with the same code.
- **Reproducibility:** each run stores its config, model versions, prompts, raw outputs and per-question results under `benchmark/results/<run-id>/`. Rerunning with the fake provider reproduces it exactly.

### 5.7 Web app
- **Ask** (home page):
  - Choose an index and model, type a question, or pick from example chips.
  - The result shows: the plain-English explanation first; the generated query (pretty-printed, copyable, editable and re-runnable); the grounded values ("'port scan' → PortScan"); a confidence badge when consensus mode is on; a guardrail checklist (each check passed or failed with the reason); a results table with pagination and column choice; a simple chart when there are aggregations; and a timings and tokens footer.
  - An abstain is shown clearly with its reason.
- **Data:** indices with document counts, fields with types and top values, and sample documents.
- **Benchmark:**
  - A list of runs.
  - A models × methods metrics table with confidence intervals.
  - A per-category breakdown.
  - A failures browser showing the gold query and the predicted query side by side, with their result counts.
- **About:** what the project is, that it began as an MSc thesis, its limits (local tool, no login), and links.
- **Visual direction:** calm and dense like a developer tool (think Linear or Vercel dashboards), shadcn components, monospace for queries, no decorative clutter.

### 5.8 README and docs
- **README:**
  - One-paragraph pitch and a screenshot.
  - A short feature list. Each item must really work.
  - Quickstart in at most 4 commands.
  - The real results table (generated).
  - Links to the docs.
  - An "About" line saying it began as an MSc thesis.
- **`docs/`:** architecture, benchmark method and results, guardrails, configuration, development and testing.
- **`ROADMAP.md`:** the non-goals from §2, each with a one-line note on what "real" would mean.

### 5.9 Build order (approach A)
- **M0, foundation:**
  - Step 0 from §5.1.
  - Scaffold backend, frontend and compose.
  - CI green.
  - `.env.example`.
- **M1, thin working path:**
  - Fixture ingest and index profile.
  - Constrained generation through OpenRouter (one open-weight model) and the fake provider, for a filter-only subset.
  - Policy validation and read-only execution.
  - The Ask page showing it.
  - `bench run` over about 10 seed questions producing real metrics.
- **M2, widen generation:**
  - Full DSL subset including aggregations.
  - Value grounding, retrieved examples, repair, input guard, abstain.
  - Plain-English explanation and consensus mode.
  - Provider pinning and model config for all batch-1 models.
- **M3, benchmark:**
  - Full CIC ingest.
  - Build, review and freeze the question set and the adversarial set.
  - Baselines, reports, confidence intervals.
  - Benchmark page.
- **M4, polish and v1.0:**
  - Data and About pages.
  - README with real numbers and a screenshot, the docs, `ROADMAP.md`, repo metadata.
  - Tag `v1.0.0`.

**Kept from legacy, as reference only:**
- The validator rule ideas.
- The CIC field mapping and index mapping.
- The 12 scenario intents, rewritten against CIC.
- The structure-comparison idea.
- The Jaccard/F1 execution metrics.
- The adversarial prompts.

The synthetic 15-document `logs_net` index and everything listed under non-goals are dropped.

## 6. Left to the builder
- Exact library and Elasticsearch versions (latest stable at build time, pinned in the lockfiles).
- Prompt wording, the field-catalog format and few-shot count.
- The exact benchmark size within 200–300 and the template families.
- Component styling details within the visual direction above.
- Cost tables for hosted models.
