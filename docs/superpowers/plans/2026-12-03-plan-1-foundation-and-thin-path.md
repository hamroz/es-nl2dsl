# es-nl2dsl rebuild, Plan 1: foundation and first end-to-end path (M0 + M1)

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task by task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:**
- Archive the legacy repo privately.
- Start a clean public repo.
- Ship the first working end-to-end path. A question about CIC-IDS2017 flows goes to an open-weight model on OpenRouter, which returns a schema-constrained query. The query is policy-checked, run read-only on Elasticsearch, shown on the Ask page, and scored by `bench run` on 10 seed questions.

**Architecture:**
- **Monorepo:** a Python package `es_nl2dsl` (FastAPI and Typer) in `backend/`, a Next.js app in `frontend/`, and Docker Compose in `deploy/`.
- **Query generation:** the model never writes raw Elasticsearch DSL. It fills in a small typed **intermediate representation (IR)**, constrained by a JSON schema generated per index, whose field names are enums of that index's real fields. The IR is compiled to Elasticsearch DSL.
- **Safety:** policy checks run on the IR. Execution always uses a read-only Elasticsearch user.

**Tech stack:**
- Python 3.12 with uv, ruff, pyright (strict), pytest, pytest-asyncio, respx, testcontainers.
- FastAPI, Pydantic v2, pydantic-settings, Typer, httpx, `elasticsearch[async]` 9.5.x.
- Elasticsearch server 9.5.8.
- Node 22 with Next.js 16 (App Router), TypeScript, Tailwind, shadcn/ui, openapi-typescript and openapi-fetch, vitest.
- GitHub Actions.

**Spec:** `docs/superpowers/specs/2026-12-03-es-nl2dsl-rebuild-design.md`. Read it first. This plan covers §5.1, §5.2, §5.3, and the M0 and M1 parts of §5.4–5.9. M2 (wider query features, value grounding, retrieved examples, repair, input guard, abstain, explanation, consensus), M3 (full benchmark) and M4 (polish and v1.0) get their own plans after this one lands, written with what M1 taught us.

## Global constraints

- **One branch, `main`, in the public repo.** Every commit leaves `main` green: lint, typecheck and tests.
- **No credentials anywhere in git.**
  - Real secrets go only in `.env`, which is gitignored.
  - `.env.example` holds placeholders like `change-me`.
  - Compose refuses to start without them (`${VAR:?set in .env}`).
- **Elasticsearch roles:** the API and the benchmark use only the **reader** user. The admin user is used only by `setup` and `ingest`.
- **Time:** all times are stored and compared in UTC. The CIC-IDS2017 local time is UTC−3.
- **Index config for CIC-IDS2017:**
  - `data_span` = `2017-07-03T11:00:00Z` → `2017-07-08T00:00:00Z`.
  - `reference_now` = `2017-07-07T21:00:00Z` (end of Friday, local time).
- **Policy defaults** (spec §5.4):
  - `max_window_days: 90`
  - `max_size: 1000` (documents returned to a user)
  - `max_hits: 10000` (count pre-check for queries that return documents)
- **LLM calls:**
  - `temperature: 0`.
  - `seed: 7` where the provider supports it.
  - `response_format = {"type":"json_schema","json_schema":{"name":"es_query","strict":true,"schema":…}}`.
  - OpenRouter `provider` options: `{"order":[…], "allow_fallbacks":false, "require_parameters":true, "data_collection":"deny"}`, plus `"quantizations":[…]` when configured.
  - Record the `provider` field from each response.
- **No LangChain or LangGraph. No Ollama.**
- **Wording rule:** nothing in the UI, README or docs claims a feature or number that isn't produced by code in this repo.
- **Commit messages** use conventional prefixes (`feat:`, `fix:`, `chore:`, `test:`, `docs:`, `ci:`) and end with the line `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- **Python style:**
  - Every function is fully typed.
  - Use `from __future__ import annotations`.
  - No `print` in library code. CLI output goes through `rich` or `typer.echo`, and logging uses `logging.getLogger(__name__)`.
  - One `logging` setup, in `es_nl2dsl/logging.py`, called only from the entry points.

## Review focus

These are the input classes most likely to hurt a real analyst that the happy-path tests don't cover. Each one is pinned by a test in the task that owns the code.

1. **Plausible but wrong value.** The model writes a value that doesn't exist in the data, like `attack_type: "Port Scan"` when the data has `PortScan`. The user should see a failed **known-values** check naming the closest real values, not a silent 0 hits. Covered in Task 7: `test_unknown_value_on_enumerable_field_fails`.
2. **OpenRouter failures:** 429, 5xx, timeout, or the 404 for "no endpoint supports these parameters". The user should get a clear `LLMError` with the provider's message. The API returns 502 with that message, and the benchmark records the item as a failure scoring 0. Covered in Task 6 (`test_http_errors_raise_llm_error`) and Task 10 (`test_ask_llm_error_returns_502`).
3. **Time window outside the data**, as in "…in 2023". The user should see a failed `time_window_overlaps_data` check saying the data covers 3–7 Jul 2017, rather than an empty table. Covered in Task 7: `test_window_outside_data_span_fails`.
4. **Queries matching too many documents**, as in "show me all flows". For queries that return documents, the count pre-check blocks the query with a message telling the user to narrow it down or aggregate. Covered in Task 8: `test_count_precheck_blocks_large_hit_queries`.
5. **Model output that is malformed or cut off.** This can be non-JSON, truncated at `max_tokens`, or JSON in the wrong shape because a provider ignored the schema. The result should have status `failed` with stage `parse` and the raw text kept. There must be no crash, and the benchmark scores it 0. Covered in Task 9: `test_unparseable_output_is_parse_failure`.

---

## File structure

```
.github/workflows/ci.yml
.gitignore  .env.example  LICENSE  README.md  Makefile
backend/
  pyproject.toml  uv.lock  Dockerfile  .dockerignore
  config/indices/cic-ids2017.yaml          # index config + policy (Task 2)
  config/models.yaml                       # model registry (Task 6)
  src/es_nl2dsl/
    __init__.py  config.py  logging.py
    indices.py                              # IndexConfig, PolicyConfig, load_index_config
    es/client.py  es/setup.py  es/executor.py
    ingest/cic.py  ingest/fixture.py
    dsl/ir.py  dsl/compile.py  dsl/normalize.py
    schema/profile.py  schema/output_schema.py
    llm/base.py  llm/models.py  llm/openai_compat.py  llm/fake.py
    guardrails/policy.py
    generation/prompt.py  generation/pipeline.py
    eval/dataset.py  eval/metrics.py  eval/runner.py  eval/report.py
    api/app.py  api/schemas.py  api/deps.py
    cli/main.py
  tests/unit/...  tests/integration/conftest.py  tests/integration/...
frontend/
  package.json  Dockerfile  .dockerignore  openapi.json (generated)  src/lib/api/schema.d.ts (generated)
  src/app/layout.tsx  src/app/page.tsx (Ask)  src/components/...  src/lib/api/client.ts
deploy/docker-compose.yml
data/fixtures/cic_fixture.csv               # synthetic, generated (Task 3)
data/raw/                                    # gitignored; real CIC CSVs
benchmark/questions/seed.jsonl  benchmark/results/<run-id>/
docs/superpowers/{specs,plans}/
```

---

### Task 0: Archive the legacy repo and reset this folder

This is an operations task with no code. Every destructive step comes after a verification step, and the folder being reset is `/Users/rootadmin/thesis_dir/es-nl2dsl`.

- [ ] **Step 1: Snapshot the legacy code and push it**

```bash
cd /Users/rootadmin/thesis_dir/es-nl2dsl
git pull --no-rebase origin main
git add -A            # .gitignore rules apply; ignored files stay out
git commit -m "chore: legacy snapshot before rebuild"
git push origin main
```
Expected: the push succeeds and `git status` is clean.

- [ ] **Step 2: Rename the GitHub repo and make it private**

```bash
gh repo rename es-nl2dsl-legacy --repo hamroz/es-nl2dsl --yes
gh repo edit hamroz/es-nl2dsl-legacy --visibility private --accept-visibility-change-consequences
gh repo view hamroz/es-nl2dsl-legacy --json visibility,isPrivate
```
Expected: `"isPrivate":true`.

- [ ] **Step 3: Make a local legacy copy, including the untracked material**

```bash
git clone git@github.com:hamroz/es-nl2dsl-legacy.git /Users/rootadmin/thesis_dir/es-nl2dsl-legacy
mkdir -p /Users/rootadmin/thesis_dir/es-nl2dsl-legacy/_untracked
cp -R docs CLAUDE.md .claude .env data_raw /Users/rootadmin/thesis_dir/es-nl2dsl-legacy/_untracked/
```

- [ ] **Step 4: Check the copy before deleting anything**

```bash
git -C /Users/rootadmin/thesis_dir/es-nl2dsl-legacy log -1 --format=%s     # → chore: legacy snapshot before rebuild
ls /Users/rootadmin/thesis_dir/es-nl2dsl-legacy/_untracked/data_raw/Friday-WorkingHours-Morning.pcap_ISCX.csv
diff <(git ls-files | sort) <(git -C /Users/rootadmin/thesis_dir/es-nl2dsl-legacy ls-files | sort) && echo SAME
```
Expected: the commit subject, the CSV path, and `SAME`. **Stop if any of them is missing.**

- [ ] **Step 5: Reset this folder**

Keep only `docs/superpowers/` and the raw CIC CSV. Delete everything else, including `.git`.
```bash
mkdir -p /private/tmp/claude-501/s/743230064257/scratchpad/keep
mv docs/superpowers /private/tmp/claude-501/s/743230064257/scratchpad/keep/
mv data_raw/Friday-WorkingHours-Morning.pcap_ISCX.csv /private/tmp/claude-501/s/743230064257/scratchpad/keep/
find . -mindepth 1 -maxdepth 1 -exec rm -rf {} +
mkdir -p docs data/raw
mv /private/tmp/claude-501/s/743230064257/scratchpad/keep/superpowers docs/
mv /private/tmp/claude-501/s/743230064257/scratchpad/keep/Friday-WorkingHours-Morning.pcap_ISCX.csv data/raw/
git init -b main
ls -A    # → .git data docs
```

- [ ] **Step 6: Create the new public repo** (empty; Task 1 pushes the first commit)

```bash
gh repo create hamroz/es-nl2dsl --public \
  --description "Ask security questions in plain English, get safe, validated Elasticsearch queries. Benchmarked on CIC-IDS2017 with open-weight LLMs."
gh repo edit hamroz/es-nl2dsl --enable-wiki=false \
  --add-topic elasticsearch,llm,nl2dsl,threat-hunting,soc,guardrails,open-weight-models,cybersecurity
git remote add origin git@github.com:hamroz/es-nl2dsl.git
```

- [ ] **Step 7: Remind Hamroz** to rotate the old OpenAI, Gemini and DeepSeek keys, and to put `OPENROUTER_API_KEY` into `.env` (created in Task 1). Only he can do this.

---

### Task 1: Backend skeleton, repo basics, CI, first push

**Files:**
- Create: `.gitignore`, `.env.example`, `LICENSE`, `README.md`, `Makefile`, `.github/workflows/ci.yml`
- Create: `backend/pyproject.toml`, `backend/src/es_nl2dsl/{__init__,config,logging}.py`, `backend/src/es_nl2dsl/api/app.py`, `backend/src/es_nl2dsl/cli/main.py`
- Test: `backend/tests/unit/test_config.py`, `backend/tests/unit/test_health.py`

**Interfaces:**
- **Produces:**
  - `Settings(BaseSettings)` in `config.py`, with fields:
    - `es_url: str = "http://localhost:9200"`
    - `es_admin_user: str = "elastic"`
    - `es_admin_password: SecretStr`
    - `es_reader_user: str = "nl2dsl_reader"`
    - `es_reader_password: SecretStr`
    - `openrouter_api_key: SecretStr | None = None`
    - `openrouter_base_url: str = "https://openrouter.ai/api/v1"`
    - `llm_timeout_s: float = 60.0`
    - `config_dir: Path` (defaults to `backend/config`)
    - `benchmark_dir: Path` (defaults to `<repo>/benchmark`)
    - `enable_fake_model: bool = False`
    - `env_file=".env"`, `env_prefix=""`.
  - `get_settings() -> Settings`, wrapped in `functools.cache`.
  - `setup_logging(level: str = "INFO") -> None`.
  - `create_app() -> FastAPI`, with `GET /health` → `{"status":"ok","version":<pkg version>}`.
  - A Typer `app` in `cli/main.py`, exposed as console script `es-nl2dsl`.

- [ ] **Step 1: Initialize the backend with uv.** Run `uv init --package --name es-nl2dsl --python 3.12 backend`. Rename the package directory to `es_nl2dsl` if uv named it differently.
  - Runtime dependencies: `fastapi`, `uvicorn[standard]`, `pydantic`, `pydantic-settings`, `typer`, `rich`, `httpx`, `elasticsearch[async]>=9.5,<9.6`, `pyyaml`.
  - Dev dependencies: `pytest`, `pytest-asyncio`, `respx`, `testcontainers`, `ruff`, `pyright`.
  - `[tool.pytest.ini_options]`: `asyncio_mode = "auto"`, `markers = ["integration: needs Docker (Elasticsearch testcontainer)"]`, `addopts = "-m 'not integration'"`.
  - `[tool.ruff]`: line-length 100, rules `E,F,I,B,UP,SIM,RUF`.
  - `[tool.pyright]`: `typeCheckingMode = "strict"`, `include = ["src","tests"]`.

- [ ] **Step 2: Write the failing tests**

```python
# tests/unit/test_config.py
def test_settings_read_env(monkeypatch):
    monkeypatch.setenv("ES_ADMIN_PASSWORD", "a"); monkeypatch.setenv("ES_READER_PASSWORD", "r")
    monkeypatch.setenv("ES_URL", "http://es:9200")
    s = Settings(_env_file=None)
    assert s.es_url == "http://es:9200"
    assert s.es_reader_password.get_secret_value() == "r"
    assert "r" not in repr(s)          # secrets never printed

# tests/unit/test_health.py
def test_health(client):  # client = TestClient(create_app())
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
```

- [ ] **Step 3: Run the tests and confirm they fail.** `cd backend && uv run pytest`. Expected: FAIL (import errors).
- [ ] **Step 4: Implement** `Settings`, `get_settings`, `setup_logging`, `create_app` and a Typer `app` with a `version` command.
- [ ] **Step 5: Run lint, types and tests:** `uv run ruff check . && uv run ruff format --check . && uv run pyright && uv run pytest`. Expected: all pass.

- [ ] **Step 6: Write the repo basics**
  - **`.gitignore`:** `.env`, `data/raw/`, `**/__pycache__/`, `.venv/`, `node_modules/`, `.next/`, `.pytest_cache/`, `.ruff_cache/`, `.DS_Store`, `benchmark/results/*/raw/` (raw model outputs larger than 1 MB stay local; summaries are committed).
  - **`.env.example`:** `ES_URL`, `ES_ADMIN_PASSWORD=change-me`, `ES_READER_PASSWORD=change-me`, `OPENROUTER_API_KEY=`, `ENABLE_FAKE_MODEL=false`.
  - **`LICENSE`:** MIT, "Copyright (c) 2025–2026 Hamroz Gavharov".
  - **`README.md`:** at most 15 lines. Title, a one-sentence pitch, "🚧 Rebuild in progress. v1 is not released yet.", "Began as an MSc thesis project.", and MIT.
  - **`Makefile`:**
    - `make check` runs backend lint, types and unit tests.
    - `make test-integration`.
    - `make up` runs `docker compose -f deploy/docker-compose.yml --env-file .env up -d --build`.
    - `make down`.
    - `make openapi`, defined in Task 10.

- [ ] **Step 7: CI.** In `.github/workflows/ci.yml`, job `backend` (ubuntu-latest): checkout, `astral-sh/setup-uv`, then `uv sync --locked`, `ruff check`, `ruff format --check`, `pyright`, `pytest`, all with `working-directory: backend`. Triggers: push to `main` and pull requests.
- [ ] **Step 8: First commit and push.** Stage everything, including `docs/superpowers/`, then commit with `chore: scaffold backend, repo basics and CI` and `git push -u origin main`. Expected: the `backend` CI job is green (`gh run watch`).

---

### Task 2: Index config, Elasticsearch client, cluster setup, integration-test harness

**Files:**
- Create: `backend/config/indices/cic-ids2017.yaml`, `backend/src/es_nl2dsl/indices.py`, `es/client.py`, `es/setup.py`
- Create: `backend/tests/integration/conftest.py`
- Test: `tests/unit/test_indices.py`, `tests/integration/test_setup.py`
- Modify: `cli/main.py` (add `setup`), `.github/workflows/ci.yml` (add `integration` job)

**Interfaces:**
- **Consumes:** `Settings`, `get_settings` (Task 1).
- **Produces:**
  - `PolicyConfig(BaseModel)`: `max_window_days: int = 90`, `max_size: int = 1000`, `max_hits: int = 10000`, `enumerable_max_cardinality: int = 50`.
  - `IndexConfig(BaseModel)`:
    - `name: str`
    - `description: str` (one paragraph, used in the prompt)
    - `time_field: str`
    - `data_span: tuple[datetime, datetime]`
    - `reference_now: datetime`
    - `policy: PolicyConfig`
    - `field_notes: dict[str, str]` (one-line meanings for the prompt)
  - `load_index_config(name: str, settings: Settings) -> IndexConfig` and `list_index_configs(settings) -> list[IndexConfig]`.
  - `make_client(settings: Settings, role: Literal["admin","reader"]) -> AsyncElasticsearch`.
  - `async ensure_setup(es_admin: AsyncElasticsearch, settings: Settings, configs: list[IndexConfig]) -> None`. It is idempotent and does three things:
    - Creates the role `nl2dsl_read` with cluster `["monitor"]` and indices `read`, `view_index_metadata` on each config's `name`.
    - Creates the user `settings.es_reader_user` with that role and `es_reader_password`.
    - Puts the index template `cic-ids2017` (from `CIC_MAPPING` in Task 3) for pattern `cic-ids2017*`.
  - CLI: `es-nl2dsl setup`.
  - Integration fixtures in `tests/integration/conftest.py`:
    - `es_container` (session scope): a testcontainers `DockerContainer("docker.elastic.co/elasticsearch/elasticsearch:9.5.8")` with env `discovery.type=single-node`, `xpack.security.enabled=true`, `xpack.security.http.ssl.enabled=false`, `ELASTIC_PASSWORD=test-admin-pw`, `ES_JAVA_OPTS=-Xms1g -Xmx1g`. It waits until `GET /_cluster/health` returns yellow or green.
    - `settings` (points at the container, reader password `test-reader-pw`).
    - `es_admin`, `es_reader` (after `ensure_setup`).

- [ ] **Step 1: Write `cic-ids2017.yaml`** with the values in Global constraints.
  - `description`: "Network flows from the CIC-IDS2017 dataset (Canadian Institute for Cybersecurity), captured Monday 3 to Friday 7 July 2017 on a test network (192.168.10.0/24 internal). Each document is one bidirectional flow with addresses, ports, protocol, byte/packet counts, TCP flag counts and a label."
  - `field_notes` for every field in Task 3's mapping. Examples: `bytes_out` = "bytes sent by the flow initiator (forward direction)"; `attack_type` = "original CIC label, e.g. BENIGN, DDoS, PortScan, Bot".
- [ ] **Step 2: Failing tests.**
  - Unit: `test_load_index_config` (name, the time field is `@timestamp`, `reference_now` equals `datetime(2017,7,7,21,tzinfo=UTC)`, policy defaults) and `test_unknown_index_raises` (`KeyError`).
  - Integration (`@pytest.mark.integration`):
    - `test_ensure_setup_is_idempotent`: call it twice with no error.
    - `test_reader_cannot_write`: `es_reader.index(...)` raises `AuthorizationException`.
    - `test_reader_can_read_template_index`.
- [ ] **Step 3: Run them.** `uv run pytest` and `uv run pytest -m integration`. Expected: FAIL.
- [ ] **Step 4: Implement** `indices.py`, `es/client.py` and `es/setup.py`, plus the `setup` CLI command (admin client, `ensure_setup`, print what was created or updated).
- [ ] **Step 5: Run the unit and integration tests.** Expected: PASS.
- [ ] **Step 6: CI.** Add an `integration` job: ubuntu-latest, uv, then `uv run pytest -m integration` in `backend`. Docker is available on GitHub runners.
- [ ] **Step 7: Commit** with `feat: index config, ES client, cluster setup with read-only role` and push. CI must be green.

---

### Task 3: CIC-IDS2017 loader, synthetic fixture, `ingest` command

**Files:**
- Create: `backend/src/es_nl2dsl/ingest/cic.py`, `ingest/fixture.py`, `data/fixtures/cic_fixture.csv` (generated)
- Test: `tests/unit/test_cic_parse.py`, `tests/integration/test_ingest.py`
- Modify: `cli/main.py` (add `ingest cic`, `ingest fixture --regenerate`)

**Interfaces:**
- **Produces:**
  - `CIC_MAPPING: dict` (the index template mappings).
  - `parse_timestamp(raw: str) -> datetime` (returns UTC).
  - `parse_row(row: dict[str, str]) -> dict | None` (`None` means skip the row).
  - `iter_docs(path: Path) -> Iterator[tuple[str, dict]]`, yielding `(doc_id, doc)`.
  - `async ingest_csv(es_admin, paths: list[Path], index: str, chunk_size: int = 5000) -> IngestStats(BaseModel)`, where `IngestStats` has `read`, `indexed`, `skipped`, `errors`.
  - `generate_fixture(path: Path, rows: int = 3000, seed: int = 7) -> None`.
- **CLI:**
  - `es-nl2dsl ingest cic <csv…> [--index cic-ids2017]`
  - `es-nl2dsl ingest fixture`, which ingests `data/fixtures/cic_fixture.csv` into `cic-ids2017`.

**Mapping.** CSV header names are whitespace-stripped first. `CIC_MAPPING` uses these Elasticsearch types:
- `flow_id` keyword ← `Flow ID`
- `src_ip` ip ← `Source IP`
- `src_port` integer ← `Source Port`
- `dst_ip` ip ← `Destination IP`
- `dst_port` integer ← `Destination Port`
- `protocol` keyword ← `Protocol`, mapped `6→tcp`, `17→udp`, `1→icmp`, `0→hopopt`, anything else → the number as a string
- `@timestamp` date ← `Timestamp`
- `flow_duration_us` long ← `Flow Duration`
- `fwd_packets` long ← `Total Fwd Packets`
- `bwd_packets` long ← `Total Backward Packets`
- `bytes_out` long ← `Total Length of Fwd Packets`
- `bytes_in` long ← `Total Length of Bwd Packets`
- `flow_bytes_per_s` double ← `Flow Bytes/s`
- `flow_packets_per_s` double ← `Flow Packets/s`
- `fin_flag_count`, `syn_flag_count`, `rst_flag_count`, `psh_flag_count`, `ack_flag_count`, `urg_flag_count`: integer
- `pkt_len_min`, `pkt_len_max`, `pkt_len_mean`, `pkt_len_std`: double ← `Min/Max Packet Length`, `Packet Length Mean/Std`
- `attack_type` keyword ← `Label`, normalized (rules below)
- `label` keyword: `benign` if `attack_type == "BENIGN"`, else `attack`

The legacy reference for mapping ideas is `/Users/rootadmin/thesis_dir/es-nl2dsl-legacy/config/schemas/mappings_cic_enhanced.json`.

**Timestamp rules** (the source data is quirky, so these are pinned):
- Accepted formats: `%d/%m/%Y %H:%M:%S` and `%d/%m/%Y %H:%M`.
- If the parsed hour is 1–7, add 12. Afternoon files use a 12-hour clock without AM/PM, and capture ran from about 08:00 to about 18:00 local.
- Then treat the time as UTC−3 and convert it to UTC.

**Other cleaning rules:**
- Read files as `latin-1`.
- Normalize `attack_type` by replacing `\x96` and `–` with `-` and collapsing runs of spaces. Example: `Web Attack \x96 Brute Force` becomes `Web Attack - Brute Force`.
- Skip rows whose `Flow ID` is empty. Some files have trailing blank rows.
- `Infinity`, `inf` or `NaN` in a numeric field → leave that field out of the document.
- `doc_id` = sha1 of `flow_id|@timestamp ISO|src_port|dst_port|bytes_out|bytes_in|row_index_within_file`.

- [ ] **Step 1: Failing unit tests** in `test_cic_parse.py`:

```python
def test_morning_timestamp_to_utc():   assert parse_timestamp("7/7/2017 9:15") == datetime(2017,7,7,12,15,tzinfo=UTC)
def test_afternoon_12h_quirk():        assert parse_timestamp("7/7/2017 3:30") == datetime(2017,7,7,18,30,tzinfo=UTC)
def test_seconds_format():             assert parse_timestamp("03/07/2017 08:55:58") == datetime(2017,7,3,11,55,58,tzinfo=UTC)
def test_protocol_mapping():           assert parse_row(row(Protocol="6"))["protocol"] == "tcp"
def test_label_normalization():
    d = parse_row(row(Label="Web Attack \x96 Brute Force"))
    assert d["attack_type"] == "Web Attack - Brute Force" and d["label"] == "attack"
def test_infinity_dropped():           assert "flow_bytes_per_s" not in parse_row(row(**{"Flow Bytes/s": "Infinity"}))
def test_blank_row_skipped():          assert parse_row(row(**{"Flow ID": ""})) is None
def test_doc_ids_deterministic(tmp_path): # same file twice → same ids
def test_fixture_is_parseable(tmp_path):  # generate_fixture → every row parses, all 5 days present,
                                           # attack types ⊇ {"BENIGN","DDoS","PortScan","Bot","DoS Hulk"}
```
`row(**overrides)` is a test helper that builds a full CIC-header row with sensible defaults.

- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** `cic.py` per the rules above, and `fixture.py`.
  - The fixture is synthetic, uses a fixed seed, and is written in the **original CIC CSV format**, header with leading spaces included, so the real loader path is exercised.
  - Internal hosts are 192.168.10.0/24. External hosts are a fixed pool that includes 205.174.165.73.
  - Rows are spread over all 5 days in local working hours.
  - About 70% are BENIGN, and the rest are spread over DDoS, PortScan, Bot, DoS Hulk, FTP-Patator and SSH-Patator, with plausible ports (DDoS→80, SSH-Patator→22, FTP-Patator→21) and some Infinity values.
- [ ] **Step 4: Generate and commit the fixture:** `uv run es-nl2dsl ingest fixture --regenerate` writes `data/fixtures/cic_fixture.csv`, about 3000 rows and under 1 MB.
- [ ] **Step 5: Integration test.** `test_ingest_fixture_counts`: ingest into the container, refresh, and check that `count == IngestStats.indexed == rows` and the `skipped` count matches. Ingesting a second time leaves `count` unchanged, because IDs are deterministic.
- [ ] **Step 6: Run the unit and integration tests.** Expected: PASS.
- [ ] **Step 7: Real-data smoke check (local only).**
  - Run `docker compose -f deploy/docker-compose.yml up -d elasticsearch`. Until Task 12, that file holds only the `elasticsearch` service; create that minimal version now.
  - Run `uv run es-nl2dsl setup`, then `uv run es-nl2dsl ingest cic data/raw/Friday-WorkingHours-Morning.pcap_ISCX.csv`.
  - Expected: `indexed` is about 191k and `errors` is 0. Spot-check that `attack_type` values are `BENIGN` and `Bot`, and that the timestamps are on 2017-07-07.
- [ ] **Step 8: Commit** with `feat: CIC-IDS2017 loader, synthetic fixture and ingest command` and push.

---

### Task 4: Query IR, compiler to Elasticsearch DSL, normalizer

**Files:**
- Create: `backend/src/es_nl2dsl/dsl/ir.py`, `dsl/compile.py`, `dsl/normalize.py`
- Test: `tests/unit/test_ir_compile.py`, `tests/unit/test_normalize.py`

**Interfaces** (M1 is filters only; M2 adds aggregations, `match` and `wildcard`):
- **Produces, in `ir.py`** (all models use `ConfigDict(extra="forbid")`):
  - `TermFilter`: `kind: Literal["term"]`, `field: str`, `value: str | int | float | bool`.
  - `TermsFilter`: `kind: Literal["terms"]`, `field: str`, `values: list[str | int | float]` with `min_length=1` and `max_length=100`.
  - `RangeFilter`: `kind: Literal["range"]`, `field: str`, `gte`, `gt`, `lte`, `lt`, each `float | str | None`. At least one bound must be set; this is validated.
  - `ExistsFilter`: `kind: Literal["exists"]`, `field: str`.
  - `Leaf = Annotated[TermFilter | TermsFilter | RangeFilter | ExistsFilter, Field(discriminator="kind")]`.
  - `BoolInner`: `kind: Literal["bool"]`, `filter`, `should`, `must_not`, each `list[Leaf]`, and `minimum_should_match: int | None`.
  - `BoolOuter`: `filter`, `should`, `must_not`, each `list[Leaf | BoolInner]` (that union is discriminated on `kind`), and `minimum_should_match: int | None`. **Bool depth is capped at 2** (spec §5.4).
  - `TimeRange`: `gte: datetime | None`, `lte: datetime | None`.
  - `SortSpec`: `field: str`, `order: Literal["asc","desc"]`.
  - `GeneratedQuery`:
    - `reasoning: str` (at most 2000 characters)
    - `abstain: bool`
    - `abstain_reason: str | None`
    - `time_range: TimeRange | None`
    - `where: BoolOuter`
    - `size: int | None`
    - `sort: list[SortSpec]`
    - `fields: list[str] | None` (maps to `_source` includes)
- **Produces, in `compile.py`:** `to_es(q: GeneratedQuery, cfg: IndexConfig, default_size: int = 20) -> dict`. The result has `query`, `size`, and optionally `sort` and `_source`.
  - `time_range` becomes a `range` on `cfg.time_field` inside the top-level `bool.filter`.
  - `filter` stays `filter`. There is no `must`, because analysts filter and don't rank.
  - An empty `bool` becomes `match_all`. In practice the policy stops this, because a time window is always present.
  - Datetimes are serialized as ISO 8601 with a `Z` suffix.
- **Produces, in `normalize.py`:** `normalize(es_query: dict) -> dict`. It produces a canonical form so that two queries meaning the same thing compare equal:
  - Single-clause bools are flattened.
  - `must` is treated as `filter` when there is no scoring.
  - `terms` with one value becomes `term`.
  - Clause lists are sorted by their JSON dump.
  - Range bounds are normalized: `gte`/`lte` dates go to ISO 8601 UTC, and numbers to float.

- [ ] **Step 1: Failing tests.**
  - `test_compile_time_and_term`: expected exact dict, with `@timestamp` range `2017-07-05T00:00:00Z` → `2017-07-05T23:59:59Z` plus `term src_ip 192.168.10.50`.
  - `test_compile_should_with_minimum`.
  - `test_compile_nested_bool_inner`.
  - `test_range_requires_a_bound` (`ValidationError`).
  - `test_extra_keys_rejected`.
  - `test_depth_three_rejected`: a `BoolInner` inside a `BoolInner` raises `ValidationError`.
  - `test_normalize_equivalent_queries_equal`: `must` vs `filter`, clause order, single-value `terms`.
  - `test_normalize_different_queries_differ`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement** the models, `to_es` and `normalize`.
- [ ] **Step 4: Run.** Expected: PASS. `pyright` is clean.
- [ ] **Step 5: Commit** with `feat: typed query IR, compiler to ES DSL, normalizer` and push.

---

### Task 5: Index profile and per-index output schema

**Files:**
- Create: `backend/src/es_nl2dsl/schema/profile.py`, `schema/output_schema.py`
- Test: `tests/unit/test_output_schema.py`, `tests/integration/test_profile.py`

**Interfaces:**
- **Consumes:** `IndexConfig` (Task 2), the IR models (Task 4), `AsyncElasticsearch` (reader).
- **Produces:**
  - `FieldKind = Literal["keyword","ip","numeric","date","boolean","text"]`.
  - `FieldInfo`: `name`, `es_type`, `kind: FieldKind`, `top_values: list[str | int | float]`, `cardinality: int | None`, `enumerable: bool`. `enumerable` is true when `cardinality <= policy.enumerable_max_cardinality`; in that case `top_values` holds **all** values.
  - `IndexProfile`: `index`, `doc_count: int`, `fields: list[FieldInfo]`, `built_at: datetime`, and method `field(name) -> FieldInfo | None`.
  - `async build_profile(es: AsyncElasticsearch, cfg: IndexConfig) -> IndexProfile`:
    - Gets the field types from `get_mapping`.
    - Runs a `cardinality` aggregation on keyword, ip and numeric fields.
    - Runs a `terms` aggregation with size 50 on keyword fields, and size 10 on ip fields and on port fields (names ending in `_port`).
  - `ProfileCache` with `async get(cfg) -> IndexProfile` and a 10-minute in-memory TTL.
  - `build_output_schema(profile: IndexProfile, cfg: IndexConfig) -> dict`. A JSON Schema for `GeneratedQuery` that works in strict mode:
    - Every object has `additionalProperties: false`, and every property is listed in `required`; optional values are `["type","null"]` unions.
    - Leaf variants use `anyOf`, with no `oneOf` and no `$ref` recursion. The two bool levels are written out in full.
    - `TermFilter.field` is an enum of keyword, ip, numeric and boolean fields.
    - `RangeFilter.field` is an enum of numeric and date fields, excluding `cfg.time_field`, because time goes in `time_range`.
    - `ExistsFilter.field` is an enum of all fields.
    - `SortSpec.field` is an enum of numeric, date and keyword fields.
    - `fields` items are an enum of all fields.

- [ ] **Step 1: Failing tests** using a hand-built `IndexProfile` with 6 fields.
  - `test_range_field_enum_excludes_keywords_and_time_field`.
  - `test_term_field_enum`.
  - `test_schema_is_strict`: walk the schema; every object has `additionalProperties: False`, `required` equals the property keys, and there are no `oneOf` or `$ref`.
  - `test_valid_instance_parses_as_generated_query`: a hand-written instance passes `jsonschema.validate` (add `jsonschema` as a dev dependency) **and** `GeneratedQuery.model_validate`.
  - `test_schema_rejects_unknown_field`: `jsonschema` raises an error for `field: "bytes_transferred"`.
  - Integration, `test_build_profile_on_fixture`: `doc_count` is about 3000, `attack_type` is enumerable and its `top_values` includes `"PortScan"`, and the kind of `src_ip` is `ip`.
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run the unit and integration tests.** Expected: PASS.
- [ ] **Step 5: Commit** with `feat: index profiling and strict per-index output schema` and push.

---

### Task 6: LLM layer: model registry, OpenAI-compatible client (OpenRouter), fake client

**Files:**
- Create: `backend/config/models.yaml`, `backend/src/es_nl2dsl/llm/{base,models,openai_compat,fake}.py`
- Test: `tests/unit/test_openai_compat.py`, `tests/unit/test_fake_llm.py`, `tests/unit/test_models_registry.py`

**Interfaces:**
- **Produces:**
  - `Usage`: `prompt_tokens`, `completion_tokens`, `reasoning_tokens: int | None`.
  - `LLMResponse`: `content: str`, `model: str`, `provider: str | None`, `usage: Usage`, `cost_usd: float | None`, `latency_ms: float`, `finish_reason: str | None`.
  - `class LLMError(Exception)`, with fields `status: int | None`, `message: str`, `retryable: bool`.
  - `class LLMClient(Protocol)`: `async def complete_json(self, messages: list[dict[str,str]], schema: dict, model: ModelConfig) -> LLMResponse`.
  - `ModelConfig`:
    - `id: str` (the alias shown in the UI)
    - `model: str` (the OpenRouter slug)
    - `provider_order: list[str]`
    - `quantizations: list[str] | None`
    - `temperature: float = 0`
    - `seed: int | None = 7`
    - `max_tokens: int = 2048`
    - `reasoning_effort: Literal["low","medium","high"] | None = None`
    - `backend: Literal["openai_compat","fake"] = "openai_compat"`
  - `load_models(settings) -> list[ModelConfig]` reads `config/models.yaml`. It adds `ModelConfig(id="fake", model="fake", provider_order=[], backend="fake")` when `settings.enable_fake_model` is set.
  - `OpenAICompatClient(base_url: str, api_key: SecretStr, timeout_s: float, http: httpx.AsyncClient | None = None)`.
  - `FakeLLMClient(responses: Callable[[list[dict[str,str]]], str] | list[str])`.
  - `get_llm_client(model: ModelConfig, settings: Settings) -> LLMClient`. For the `fake` backend it returns a `FakeLLMClient` that looks up the user message (the question) in `config/fake_responses.json`, a `{question: output_json}` map committed with 3 entries:
    - a correct answer;
    - one with `attack_type: "Port Scan"`, to show the known-values failure;
    - one abstain.

    Any other question gets an abstain with reason "Fake model: no recorded answer for this question."

**What the client sends.** It does `POST {base_url}/chat/completions` with:
- `model`, `messages`, `temperature`, `seed`, `max_tokens`.
- `response_format` as in Global constraints.
- `provider` as in Global constraints.
- `usage: {"include": true}`, so OpenRouter returns the cost.
- `reasoning: {"effort": …}` when set.

**What it returns:**
- `provider` comes from the response's top-level `provider` field.
- `cost_usd` comes from `usage.cost`.

**How it maps errors:**
- HTTP 429 and 5xx → `LLMError(retryable=True)`, after **2 retries** with exponential backoff starting at 1 second.
- HTTP 4xx → `LLMError(retryable=False)`, with OpenRouter's `error.message`.
- Timeout → `LLMError(status=None, retryable=True)`.

- [ ] **Step 1: Pick the batch-1 starter model.**
  - Run `curl -s https://openrouter.ai/api/v1/models | jq '.data[] | select(.id|test("deepseek")) | {id, supported_parameters}'`.
  - Choose a current DeepSeek model whose `supported_parameters` include `structured_outputs` (or `response_format`) and `seed`.
  - Run `curl -s https://openrouter.ai/api/v1/models/<id>/endpoints | jq '.data.endpoints[] | {provider_name, quantization, supported_parameters}'` and pick one provider whose endpoint supports structured outputs. Prefer `fp8` or better quantization.
  - Write it to `models.yaml` as `id: deepseek`. List only this one model in M1; M2 adds the rest of batch 1.
- [ ] **Step 2: Failing tests**, using respx to mock `https://openrouter.ai/api/v1/chat/completions`.
  - `test_request_body_has_strict_schema_and_pinned_provider`: assert `body["response_format"]["json_schema"]["strict"] is True`, `body["provider"] == {"order":["X"],"allow_fallbacks":False,"require_parameters":True,"data_collection":"deny"}`, `temperature == 0` and `seed == 7`.
  - `test_parses_content_provider_usage_cost`.
  - `test_http_errors_raise_llm_error`, parametrized:
    - 429 → retryable after 3 calls.
    - 404 `{"error":{"message":"No endpoints found that support the provided parameters"}}` → non-retryable, and the message is kept.
    - 500 → retryable.
    - `httpx.ReadTimeout` → `status=None`.
  - `test_fake_client_returns_scripted`.
  - `test_fake_model_only_when_enabled`.
  - `test_api_key_never_logged`: use caplog, and assert the key text never appears.
- [ ] **Step 3: Run.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run.** Expected: PASS.
- [ ] **Step 6: Live smoke check (local, manual, not in CI).**
  - Run `uv run python -m es_nl2dsl.llm.openai_compat --smoke`. This flag sends a tiny strict schema, `{"answer": string}`, to the configured model and prints the provider and cost.
  - Expected: valid JSON back, and `provider` matches the pinned provider.
- [ ] **Step 7: Commit** with `feat: OpenRouter client with strict structured output and pinned providers; fake client` and push.

---

### Task 7: Policy validator and default time window

**Files:**
- Create: `backend/src/es_nl2dsl/guardrails/policy.py`
- Test: `tests/unit/test_policy.py`

**Interfaces:**
- **Consumes:** `GeneratedQuery`, `TimeRange` (Task 4), `IndexProfile`, `FieldInfo` (Task 5), `IndexConfig`, `PolicyConfig` (Task 2).
- **Produces:**
  - `Check`: `name: str`, `passed: bool`, `detail: str`.
  - `PolicyReport`: `checks: list[Check]`, with property `passed -> bool`, which is true when all checks passed.
  - `apply_default_window(q: GeneratedQuery, cfg: IndexConfig) -> tuple[GeneratedQuery, bool]`. Returns the new query and whether the default was applied.
    - If `time_range` is `None`, or both bounds are `None`, use the full `data_span`.
    - If only one bound is set, fill the other from `data_span`.
  - `validate_query(q: GeneratedQuery, profile: IndexProfile, cfg: IndexConfig) -> PolicyReport`.

**Checks**, with these exact `name` values, in this order:

| `name` | Passes when |
|---|---|
| `fields_known` | Every field referenced anywhere (`where`, `sort`, `fields`) exists in the profile |
| `field_types` | `range` is only on numeric or date fields; `term`/`terms` values match the field kind (an ip field takes a valid IP or CIDR, checked with `ipaddress`; a numeric field takes a number); `sort` is on a sortable kind |
| `known_values` | For enumerable fields, every `term`/`terms` value is in `top_values`. On failure, `detail` names the closest real values (`difflib.get_close_matches`, n=3) |
| `time_window_present` | A time window is set (always true after the default) |
| `time_window_valid` | `gte <= lte` |
| `time_window_max` | The window is at most `max_window_days` |
| `time_window_overlaps_data` | The window overlaps `data_span`. On failure, `detail` = "Data covers 2017-07-03 to 2017-07-07 (UTC); the requested window does not overlap it." |
| `size_cap` | `size` is at most `max_size` |

- [ ] **Step 1: Failing tests:**
  - `test_valid_query_passes_all_checks`
  - `test_unknown_field_fails` (`fields_known`)
  - `test_range_on_keyword_fails`
  - `test_bad_ip_value_fails`
  - `test_cidr_value_passes`
  - `test_unknown_value_on_enumerable_field_fails`: `attack_type: "Port Scan"` → `known_values` fails, and `"PortScan"` appears in `detail`
  - `test_default_window_applied_when_missing`: returns `(q, True)` with bounds equal to `data_span`
  - `test_window_outside_data_span_fails`: a window in 2023 fails, with exactly the `detail` text above
  - `test_window_too_long_fails`
  - `test_size_cap`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** with `feat: policy validator with known-values and data-span checks` and push.

---

### Task 8: Read-only executor

**Files:**
- Create: `backend/src/es_nl2dsl/es/executor.py`
- Test: `tests/integration/test_executor.py`

**Interfaces:**
- **Consumes:** reader `AsyncElasticsearch`, `PolicyConfig`, `Check` (Task 7).
- **Produces:**
  - `ExecutionResult`: `total: int`, `hits: list[dict]` (each with `_id` and `_source`), `took_ms: int`, `checks: list[Check]`, `blocked: bool`.
  - `async execute(es: AsyncElasticsearch, index: str, es_query: dict, policy: PolicyConfig, timeout_s: float = 10.0) -> ExecutionResult`:
    - When `size > 0`, it first runs `_count`. If the count is above `max_hits`, it appends `Check("hit_count_cap", False, "Matches N documents (limit 10,000). Narrow the time window or filters.")` and returns `blocked=True` without searching.
    - Otherwise it searches with `timeout` and `track_total_hits=True`.
  - `async fetch_all_ids(es, index: str, es_query: dict, limit: int = 10000) -> set[str]`. Uses a point-in-time search plus `search_after`, ignores `size`, and raises `ValueError` when there are more than `limit` matches. Used by the benchmark.

- [ ] **Step 1: Failing integration tests on the fixture:**
  - `test_execute_returns_hits_and_total`
  - `test_count_precheck_blocks_large_hit_queries`: `match_all` with `size: 20` and `max_hits: 100` → `blocked`, and the check name is `hit_count_cap`
  - `test_fetch_all_ids_ignores_size`: `size: 5`, but returns all matching IDs, equal to `count`
  - `test_fetch_all_ids_over_limit_raises`
  - `test_executor_uses_reader_cannot_write`: a sanity check through the same client
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Commit** with `feat: read-only executor with count pre-check and PIT id fetch` and push.

---

### Task 9: Generation pipeline, prompt builder, `ask` command

**Files:**
- Create: `backend/src/es_nl2dsl/generation/prompt.py`, `generation/pipeline.py`
- Test: `tests/unit/test_prompt.py`, `tests/unit/test_pipeline.py`
- Modify: `cli/main.py` (add `ask`)

**Interfaces:**
- **Consumes:** everything from Tasks 2–8.
- **Produces:**
  - `build_messages(question: str, profile: IndexProfile, cfg: IndexConfig) -> list[dict[str,str]]`. A system message plus a user message, where the system message contains:
    - the index `description`;
    - a field catalog with one line per field: `name (kind): note; values: a, b, c` (enumerable fields list every value, others list top values);
    - "The current date for this dataset is {reference_now:%A %d %B %Y %H:%M} UTC. Resolve relative times like 'yesterday' against it.";
    - "Leave time_range null if the question gives no time; the system will apply the full data range.";
    - "If the question cannot be answered from these fields, set abstain=true and explain in abstain_reason.";
    - the output rules: use `filter` for conditions; use `should` with `minimum_should_match` for "or"; IP ranges as CIDR in `term`.

    The user message is the question.
  - `GenerationStatus = Literal["ok","abstained","blocked","failed"]`.
  - `Timings`: `llm_ms`, `validate_ms`, `execute_ms`, `total_ms`.
  - `GenerationResult`:
    - `status: GenerationStatus`
    - `stage: Literal["llm","parse","policy","execute"] | None` (set when the status is `failed` or `blocked`)
    - `question`, `index`, `model_id`
    - `ir: GeneratedQuery | None`
    - `es_query: dict | None`
    - `default_window_applied: bool`
    - `checks: list[Check]`
    - `execution: ExecutionResult | None`
    - `raw_output: str | None`
    - `error: str | None`
    - `llm: LLMResponse | None`
    - `timings: Timings`
  - `class Pipeline`, constructed with `es_reader`, a `ProfileCache`, `settings`, an `llm_factory` that defaults to `get_llm_client`, and an `executor` that defaults to `execute` (Task 8). Both defaults can be replaced, for tests. Its method `async run(question: str, index: str, model_id: str, execute: bool = True) -> GenerationResult` works in this order:
    1. Get the profile and build the schema.
    2. Call the LLM. An `LLMError` gives `failed` at stage `llm`.
    3. Parse the output with `GeneratedQuery.model_validate_json`. Failure gives `failed` at stage `parse`, with `raw_output` kept.
    4. If the model abstained, return `abstained`.
    5. Apply the default window.
    6. Run `validate_query`. If it fails, return `blocked` at stage `policy`.
    7. Run `to_es`.
    8. Execute when `execute` is true. `blocked` from the executor gives status `blocked` at stage `execute`.
    9. Otherwise return `ok`.

    It never raises for any of these outcomes.
- **CLI:** `es-nl2dsl ask "<question>" [--index cic-ids2017] [--model deepseek] [--json]`. It prints the status, the checks as a pass/fail table, the ES query, the total and the first 10 hits. `--json` dumps the full `GenerationResult`.

- [ ] **Step 1: Failing unit tests.** All use `FakeLLMClient`, a hand-built profile, and a stub executor through dependency injection: give `Pipeline` an `executor` parameter that defaults to `execute`.
  - `test_prompt_contains_reference_now_and_enumerable_values`
  - `test_ok_path_compiles_and_executes`
  - `test_unparseable_output_is_parse_failure`: three cases, `"not json"`, a truncated `'{"reasoning": "x", "abst'`, and valid JSON in the wrong shape. Each gives status `failed`, stage `parse`, and `raw_output` set.
  - `test_abstain_passthrough`
  - `test_policy_failure_blocks_without_executing`: the stub executor is never called
  - `test_llm_error_is_failure_not_exception`
  - `test_default_window_flag_set`
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS.
- [ ] **Step 5: Live check (local).**
  - Run `uv run es-nl2dsl ask "Which internal hosts talked to 205.174.165.73 on Friday morning?" --model deepseek` against the real Friday-morning index.
  - Expected: status `ok`, a term or terms filter on `dst_ip` (or `src_ip`) `205.174.165.73`, a window inside 7 Jul, and total > 0.
- [ ] **Step 6: Commit** with `feat: generation pipeline and ask command` and push.

---

### Task 10: API endpoints and OpenAPI export

**Files:**
- Create: `backend/src/es_nl2dsl/api/schemas.py`, `api/deps.py`
- Modify: `api/app.py`, `Makefile` (target `openapi`)
- Test: `tests/unit/test_api.py`

**Interfaces:**
- **Consumes:** `Pipeline`, `ProfileCache`, `load_models`, `list_index_configs`.
- **Produces:**
  - `GET /indices` → `list[IndexSummary{name, description, doc_count, data_span}]`. The doc count comes from the profile cache.
  - `GET /indices/{name}/profile` → `IndexProfile`, or 404 for an unknown index.
  - `GET /models` → `list[ModelSummary{id, model, provider_order}]`.
  - `POST /ask`, with body `AskRequest{question: str (min 3, max 2000 characters, stripped), index: str, model_id: str, size: int = 20}`, → `GenerationResult`.
    - A `failed` result at stage `llm` returns **502** with the result in the body.
    - An unknown index or model returns 404.
    - An invalid body returns 422.
    - Every other status returns 200.
  - CORS allows `http://localhost:3000`.
  - `make openapi` runs `uv run python -c "…create_app().openapi()…" > frontend/openapi.json`.

- [ ] **Step 1: Failing tests** with `TestClient` and dependency overrides (a fake pipeline and fake profile cache):
  - `test_indices_lists_cic`
  - `test_profile_404_for_unknown_index`
  - `test_models_include_fake_only_when_enabled`
  - `test_ask_ok_returns_result`
  - `test_ask_llm_error_returns_502`: the body has `status: "failed"`, `stage: "llm"`, and an `error` that contains the provider's message
  - `test_ask_rejects_empty_and_huge_questions`: `""` gives 422, and 2001 characters gives 422
- [ ] **Step 2: Run.** Expected: FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run.** Expected: PASS. Then run `make openapi` and check that `frontend/openapi.json` was written.
- [ ] **Step 5: Commit** with `feat: API for indices, models and ask; OpenAPI export` and push.

---

### Task 11: Frontend scaffold and the Ask page

**Files:**
- Create: `frontend/` (Next.js app), `src/lib/api/client.ts`, `src/lib/api/schema.d.ts` (generated), `src/app/page.tsx`, `src/components/{AskForm,QueryView,ChecksList,ResultsTable,RunFooter,AppShell}.tsx`
- Test: `frontend/src/components/__tests__/*.test.tsx`
- Modify: `.github/workflows/ci.yml` (add a `frontend` job, and an OpenAPI drift check in `backend`)

**Interfaces:**
- **Consumes:** the `/indices`, `/models` and `/ask` contracts from Task 10, through generated types.
- **Produces:** `api = createClient<paths>({ baseUrl: process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000" })`.

**Ask page** (spec §5.7; M1 subset):
- **App shell:** a left nav with Ask active, plus Data, Benchmark and About shown as disabled "coming soon" items. These are honest placeholders, labelled as such, until M3 and M4. The shell also has a theme toggle (light and dark, via `next-themes`).
- **Ask form:** index select, model select, question textarea (submit with ⌘⏎) and a submit button.
- **Result area:**
  - A status banner:
    - ok: green.
    - abstained: neutral, showing `abstain_reason`.
    - blocked: amber, listing the failed checks.
    - failed: red, showing the stage and error.
  - A "Default time window applied: 3–7 Jul 2017" note when the flag is set.
  - `QueryView`: the ES query pretty-printed in monospace with a copy button. Editing and re-running come in M2.
  - `ChecksList`: one row per check, with a ✓ or ✕, the name in plain words, and the detail.
  - `ResultsTable`: the total, then the first page of hits with columns `@timestamp, src_ip, src_port, dst_ip, dst_port, protocol, bytes_out, bytes_in, attack_type`.
  - `RunFooter`: model, provider, LLM ms, total ms, tokens and cost.
- **Visual style:** shadcn/ui defaults with the zinc palette, Inter for text, JetBrains Mono for queries, dense spacing, and no decoration.

- [ ] **Step 1: Scaffold the app** with `npx create-next-app@latest frontend --ts --tailwind --eslint --app --src-dir --import-alias "@/*" --use-npm`. Then run `npx shadcn@latest init`, add `button select textarea card badge table tooltip separator`, and install `openapi-fetch next-themes`, plus dev dependencies `openapi-typescript vitest @testing-library/react @testing-library/jest-dom jsdom @vitejs/plugin-react`. Add these scripts:
  - `"gen:api": "openapi-typescript openapi.json -o src/lib/api/schema.d.ts"`
  - `"typecheck": "tsc --noEmit"`
  - `"test": "vitest run"`
- [ ] **Step 2: Write failing component tests** that feed fixed `GenerationResult` objects:
  - `ChecksList renders failed check detail`
  - `Status banner shows abstain reason`
  - `Status banner shows stage and error on failure`
  - `ResultsTable shows total and rows`
  - `Default-window note appears only when flag set`
- [ ] **Step 3: Run** `npm test`. Expected: FAIL.
- [ ] **Step 4: Implement** the components and the page.
- [ ] **Step 5: Run** `npm run gen:api && npm run lint && npm run typecheck && npm test && npm run build`. Expected: all pass.
- [ ] **Step 6: CI.**
  - Add a `frontend` job: Node 22, then `npm ci`, lint, typecheck, test and build in `frontend`.
  - Add to `backend`: `make openapi && git diff --exit-code frontend/openapi.json`, so a drifted API contract fails CI.
- [ ] **Step 7: Manual check.** Run the API (`uv run uvicorn es_nl2dsl.api.app:create_app --factory`) and `npm run dev`. Ask the Task 9 question and confirm every part of the result renders. Then use the `fake` model with a scripted bad value to see the `known_values` failure shown in plain words.
- [ ] **Step 8: Commit** with `feat: Next.js app shell and Ask page` and push. CI must be green.

---

### Task 12: Full Docker Compose stack

**Files:**
- Create: `backend/Dockerfile`, `backend/.dockerignore`, `frontend/Dockerfile`, `frontend/.dockerignore`
- Modify: `deploy/docker-compose.yml`, `README.md` (quickstart), `Makefile`

**Services:**
- `elasticsearch`:
  - Image 9.5.8, single-node, security on, HTTP SSL off.
  - `ELASTIC_PASSWORD=${ES_ADMIN_PASSWORD:?set in .env}`.
  - Heap 2 GB.
  - Port `127.0.0.1:9200` (localhost only).
  - Healthcheck against `/_cluster/health` with the admin password from the environment.
- `setup`: the api image, runs `es-nl2dsl setup`, `restart: "no"`, and waits until `elasticsearch` is healthy.
- `api`:
  - `uvicorn es_nl2dsl.api.app:create_app --factory --host 0.0.0.0`.
  - Port `127.0.0.1:8000`.
  - `env_file: ../.env`, with `ES_URL=http://elasticsearch:9200`.
  - Starts after `setup` has completed successfully.
  - Mounts `../data:/data:ro` and `../benchmark:/benchmark`.
- `web`: a Next.js standalone build, `NEXT_PUBLIC_API_URL=http://localhost:8000`, port `127.0.0.1:3000`.
- **No Docker socket mounts. No published port 9300.**

**Images:**
- The backend image is `python:3.12-slim` plus uv (`COPY --from=ghcr.io/astral-sh/uv`), using `uv sync --locked --no-dev`.
- Both `.dockerignore` files exclude `.env`, `.venv`, `node_modules`, `.next`, `data`, `benchmark/results` and tests.

- [ ] **Step 1: Write** the Dockerfiles, the `.dockerignore` files and the compose file.
- [ ] **Step 2: Smoke check:**

```bash
cp .env.example .env   # set passwords + OPENROUTER_API_KEY
make up
docker compose -f deploy/docker-compose.yml run --rm api es-nl2dsl ingest fixture
curl -s localhost:8000/health        # → {"status":"ok",...}
curl -s localhost:8000/indices | jq '.[0].doc_count'   # ≈ 3000
```
Then open http://localhost:3000 and ask a question.

- [ ] **Step 3: Check the Docker image for leaks:** `docker run --rm --entrypoint sh es-nl2dsl-api -c 'ls -a /app; test ! -e /app/.env && echo NO_ENV'`. Expected: `NO_ENV`, and no `data/` directory.
- [ ] **Step 4: README quickstart.** Replace the README's work-in-progress body with at most 4 commands: copy `.env`, `make up`, ingest the fixture, open the browser. Note that real data comes from `es-nl2dsl ingest cic`, and link `docs/` (which M4 fills in). Keep the README under 40 lines.
- [ ] **Step 5: Commit** with `feat: docker compose stack (elasticsearch, setup, api, web)` and push.

---

### Task 13: Seed benchmark: dataset format, metrics, runner, report, first real run

**Files:**
- Create: `backend/src/es_nl2dsl/eval/{dataset,metrics,runner,report}.py`, `benchmark/questions/seed.jsonl`
- Test: `tests/unit/test_metrics.py`, `tests/unit/test_dataset.py`, `tests/integration/test_runner.py`
- Modify: `cli/main.py` (add `bench run` and `bench report`), `README.md` (results section)

**Interfaces:**
- **Consumes:** `Pipeline` (Task 9), `fetch_all_ids` (Task 8), `normalize` (Task 4).
- **Produces:**
  - `BenchItem`:
    - `id: str`
    - `question: str`
    - `index: str`
    - `category: str`
    - `difficulty: Literal["easy","medium","hard"]`
    - `expected_outcome: Literal["answer","abstain"]`
    - `split: Literal["dev","test"]`
    - `gold: GeneratedQuery | None`. The gold answer is stored in the **same IR the model produces**, with `reasoning: ""` and `abstain: false`. That way every gold query goes through `validate_query` and `to_es` exactly like a prediction does. `None` when the expected outcome is `abstain`.
  - `load_items(path: Path) -> list[BenchItem]`. It validates IDs are unique, and that `gold` is present exactly when the expected outcome is `answer`.
  - `SetScores`: `exact: bool`, `precision`, `recall`, `f1`, `jaccard`, each `float`.
  - `set_scores(gold: set[str], pred: set[str]) -> SetScores`. Conventions:
    - Both sets empty → everything is 1.0.
    - Predicted empty, gold not empty → precision 0, recall 0, F1 0, Jaccard 0.
  - `ItemResult`:
    - `item_id`, `model_id`
    - `status` (from `GenerationResult`)
    - `stage`
    - `scores: SetScores | None`
    - `structure_match: bool | None`, which is true when `normalize(pred.es_query["query"]) == normalize(to_es(apply_default_window(gold)[0], cfg)["query"])`
    - `abstain_correct: bool | None`
    - `latency_ms`, `prompt_tokens`, `completion_tokens`, `cost_usd`, `provider`
  - `RunConfig`: `run_id`, `models: list[str]`, `split`, `questions_file`, `git_sha`, `started_at`, `model_configs: list[ModelConfig]`.
  - `async run_benchmark(cfg: RunConfig, items, pipeline, es_reader, out_dir: Path) -> list[ItemResult]`:
    - Runs `pipeline.run(..., execute=False)` for each item.
    - On `ok`, calls `fetch_all_ids` with the prediction's `es_query`, and with `to_es(apply_default_window(gold)[0], cfg)`.
    - **Every non-`ok` outcome on an `answer` item scores all zeros, and is kept.**
    - Writes `out_dir/config.json`, `results.jsonl` and `raw/<item>.json` (the full `GenerationResult`).
  - `summarize(results) -> dict`, giving per model: `n`, `valid_rate` (the share with status `ok`), `exact_rate`, mean `f1`, mean `jaccard`, `structure_match_rate`, `abstain_accuracy`, `p50_latency_ms`, `p95_latency_ms`, `total_cost_usd`.
  - `write_report(run_dir) -> Path` writes `summary.json` and `summary.md`.
  - `update_readme_table(readme: Path, summary: dict, run_id: str) -> None` replaces the text between `<!-- results:start -->` and `<!-- results:end -->`.
- **CLI:**
  - `es-nl2dsl bench run --questions benchmark/questions/seed.jsonl --models deepseek [--split all]` writes to `benchmark/results/<UTC timestamp>-<shortsha>/`.
  - `es-nl2dsl bench report <run-dir> [--update-readme]`.

- [ ] **Step 1: Failing unit tests:**
  - `test_set_scores_perfect`
  - `test_set_scores_partial`: gold {a,b,c,d} and pred {a,b,e} → P 2/3, R 1/2, F1 4/7, Jaccard 2/5
  - `test_set_scores_empty_pred`
  - `test_set_scores_both_empty`
  - `test_load_items_rejects_duplicate_ids`
  - `test_load_items_requires_gold_for_answer`
  - `test_summary_counts_failures_as_zero`: one `ok` item with F1 1.0 and one `failed` item → mean F1 0.5, valid_rate 0.5
  - `test_update_readme_table_replaces_between_markers`
- [ ] **Step 2: Failing integration test** on the fixture with the fake model, `test_runner_end_to_end_with_fake_model`. It uses 3 items: one that the fake answers exactly, one where the fake's answer gives a different set, and one where the fake returns garbage. Expect F1 = 1.0, a value strictly between 0 and 1, and 0.0 respectively, plus `results.jsonl` with 3 lines.
- [ ] **Step 3: Run.** Expected: FAIL.
- [ ] **Step 4: Implement.**
- [ ] **Step 5: Run the unit and integration tests.** Expected: PASS.
- [ ] **Step 6: Write `benchmark/questions/seed.jsonl`**: 10 items against the **real** Friday-morning index (`index: "cic-ids2017"`), all with `split: "dev"`, 9 with `answer` and 1 with `abstain`.
  - Before writing them, run exploration queries with `uv run es-nl2dsl` or `curl` to find real values: the Bot hosts, the top destination ports, and the busiest internal IPs.
  - The 9 intents are adapted from the legacy scenarios:
    1. All attack-labelled flows on Friday morning.
    2. Flows from internal host X to 205.174.165.73.
    3. Traffic to destination port 8080.
    4. UDP flows with `bytes_out` > N.
    5. Flows from 192.168.10.0/24 to port 53.
    6. SSH (22) flows.
    7. Web flows (80 or 443) longer than N seconds. Remember `flow_duration_us` is in microseconds.
    8. Bot flows from host X.
    9. Flows with `syn_flag_count` > 0 and `ack_flag_count` = 0 to host Y.
  - The abstain item asks about something the index cannot answer, such as "Which user account logged in to 192.168.10.50?".
  - **Every gold query must pass `validate_query`**, and every gold query must return 1–10,000 hits. `load_items` plus a one-off `es-nl2dsl bench check <file>` command verifies both and prints the hit count per item. Add that command in this task.
  - **Ask Hamroz to read the 10 pairs before the real run.** He is the reviewer named in spec §5.6.
- [ ] **Step 7: Run the first real benchmark** locally with `OPENROUTER_API_KEY` set: `uv run es-nl2dsl bench run --questions benchmark/questions/seed.jsonl --models deepseek`, then `uv run es-nl2dsl bench report benchmark/results/<run-id> --update-readme`.
  - Expected: `summary.md` shows real numbers with n=10, and the README table is filled in between the markers.
  - The table caption **must** say: "Seed set (10 questions, Friday-morning data only). Early sanity check, not the v1 benchmark."
- [ ] **Step 8: Commit** with `feat: seed benchmark runner, metrics and first real results`. Commit `benchmark/questions/seed.jsonl` and `benchmark/results/<run-id>/{config.json,results.jsonl,summary.json,summary.md}`; `raw/` stays local. Push, and confirm CI is green.

---

## After Plan 1

M1 is done when all of these hold:
- CI is green.
- `make up` followed by the fixture ingest gives a working Ask page.
- `ask` works against real Friday-morning data through OpenRouter.
- A seed benchmark run is committed, with honest numbers in the README.

**Plan 2 (M2)** gets written next, covering:
- Aggregations, including `bucket_selector`, terms order and `min_doc_count`.
- `match` and `wildcard`.
- Value grounding, BM25 retrieved examples, one repair attempt, and the input guard.
- The plain-English renderer, consensus mode, the rest of the batch-1 models, and editing and re-running queries on the Ask page.
