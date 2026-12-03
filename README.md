# es-nl2dsl

Ask security questions in plain English and get validated Elasticsearch queries.

Started as my MSc thesis; now a personal project.

## Quickstart

Needs Docker. Uses a small synthetic dataset, so no download is required.

```bash
cp .env.example .env     # replace the two change-me passwords; add OPENROUTER_API_KEY
make up                  # elasticsearch, setup, api and web
make fixture             # load the synthetic fixture (about 3000 flows)
# then open http://localhost:3000 and ask a question
```

`make fixture` runs as the `tools` service, the only container besides `setup` that gets the Elasticsearch admin password; the API runs with the reader user only.

API on `http://localhost:8000` (`/docs` for the OpenAPI UI). Everything binds to localhost only.
To try it without an OpenRouter key, set `ENABLE_FAKE_MODEL=true` in `.env` and pick the `fake`
model. It knows three questions: "Show bot traffic on Friday morning", "Show port scan flows"
and "What's the weather today?".

Real data: put CIC-IDS2017 CSV files in `data/raw/`, then `make ingest-cic CSV='data/raw/*.csv'`
(or `es-nl2dsl ingest cic <csv>` outside Docker).

Design spec, including parts not built yet:
[`docs/superpowers/specs/2026-12-03-es-nl2dsl-rebuild-design.md`](docs/superpowers/specs/2026-12-03-es-nl2dsl-rebuild-design.md).

## Results

<!-- results:start -->
No benchmark results yet.
<!-- results:end -->

## License

MIT
