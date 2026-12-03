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
To try it without an OpenRouter key, set `ENABLE_FAKE_MODEL=true` in `.env` (canned answers).

Real data: `es-nl2dsl ingest cic <csv>` (CIC-IDS2017 CSV files).

More in [`docs/`](docs/).

## Results

<!-- results:start -->
No benchmark results yet.
<!-- results:end -->

## License

MIT
