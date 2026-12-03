from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

import pytest
from _gen_support import profile, settings
from elastic_transport import ApiResponseMeta, HttpHeaders, NodeConfig
from elasticsearch import (
    ApiError,
    AuthenticationException,
    AuthorizationException,
    NotFoundError,
)
from elasticsearch import ConnectionError as ESConnectionError
from fastapi.testclient import TestClient

from es_nl2dsl.api.app import create_app
from es_nl2dsl.api.deps import get_pipeline, get_profile_cache
from es_nl2dsl.config import Settings
from es_nl2dsl.generation.pipeline import (
    GenerationResult,
    UnknownIndexError,
    UnknownModelError,
)
from es_nl2dsl.indices import IndexConfig
from es_nl2dsl.schema.profile import IndexProfile

LOADED = (
    datetime(2017, 7, 7, 11, 59, 10, tzinfo=UTC),
    datetime(2017, 7, 7, 15, 59, 50, tzinfo=UTC),
)


class FakeCache:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error

    async def get(self, cfg: IndexConfig) -> IndexProfile:
        if self.error is not None:
            raise self.error
        return profile().model_copy(
            update={"index": cfg.name, "doc_count": 191033, "time_span": LOADED}
        )


def _api_error(cls: type[ApiError], status: int, message: str) -> ApiError:
    meta = ApiResponseMeta(
        status=status,
        http_version="1.1",
        headers=HttpHeaders(),
        duration=0.0,
        node=NodeConfig("http", "localhost", 9200),
    )
    return cls(message, meta, {"error": message})


class FakePipeline:
    def __init__(self, result: GenerationResult | Exception) -> None:
        self.result = result
        self.calls: list[dict[str, Any]] = []

    async def run(
        self, question: str, index: str, model_id: str, execute: bool = True, size: int = 20
    ) -> GenerationResult:
        self.calls.append(
            {"question": question, "index": index, "model_id": model_id, "size": size}
        )
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


def _result(**kw: Any) -> GenerationResult:
    base: dict[str, Any] = {"status": "ok", "question": "q?", "index": "cic-ids2017"}
    base["model_id"] = "fake"
    return GenerationResult.model_validate({**base, **kw})


def _client(
    pipeline: FakePipeline | None = None,
    cache: FakeCache | None = None,
    s: Settings | None = None,
) -> TestClient:
    app = create_app(s or settings())
    app.dependency_overrides[get_pipeline] = lambda: pipeline or FakePipeline(_result())
    app.dependency_overrides[get_profile_cache] = lambda: cache or FakeCache()
    return TestClient(app)


def _ask(client: TestClient, **kw: Any) -> Any:
    body = {"question": "show bot traffic", "index": "cic-ids2017", "model_id": "fake", **kw}
    return client.post("/ask", json=body)


def test_health() -> None:
    assert _client().get("/health").json()["status"] == "ok"


def test_indices_lists_cic() -> None:
    r = _client().get("/indices")
    assert r.status_code == 200
    (item,) = [i for i in r.json() if i["name"] == "cic-ids2017"]
    assert item["doc_count"] == 191033
    assert item["data_span"] == ["2017-07-03T11:00:00Z", "2017-07-08T00:00:00Z"]
    assert item["loaded_span"] == ["2017-07-07T11:59:10Z", "2017-07-07T15:59:50Z"]
    assert item["description"]


def test_indices_loaded_span_null_when_unknown() -> None:
    class EmptyCache(FakeCache):
        async def get(self, cfg: IndexConfig) -> IndexProfile:
            return profile().model_copy(update={"index": cfg.name, "doc_count": 0})

    (item,) = _client(cache=EmptyCache()).get("/indices").json()
    assert item["loaded_span"] is None


_MISSING = "Index cic-ids2017 has no data yet: run `make fixture` or `es-nl2dsl ingest cic`"
_REJECTED = "Elasticsearch rejected the reader credentials; re-run setup"


@pytest.mark.parametrize("path", ["/indices", "/indices/cic-ids2017/profile"])
@pytest.mark.parametrize(
    ("error", "status", "message"),
    [
        (_api_error(NotFoundError, 404, "index_not_found_exception"), 409, _MISSING),
        (_api_error(AuthenticationException, 401, "security_exception"), 502, _REJECTED),
        (_api_error(AuthorizationException, 403, "security_exception"), 502, _REJECTED),
        (_api_error(ApiError, 500, "internal"), 503, "Elasticsearch unavailable"),
        (ESConnectionError("refused"), 503, "Elasticsearch unavailable"),
    ],
)
def test_es_errors_are_reported_honestly(
    path: str, error: Exception, status: int, message: str
) -> None:
    r = _client(cache=FakeCache(error)).get(path)
    assert r.status_code == status
    assert r.json() == {"detail": message}


def test_unexpected_error_is_json_500_with_cors_headers() -> None:
    app = create_app(settings())
    app.dependency_overrides[get_profile_cache] = lambda: FakeCache(RuntimeError("bug"))
    r = TestClient(app).get("/indices", headers={"Origin": "http://localhost:3000"})
    assert r.status_code == 500
    assert r.json() == {"detail": "Internal server error"}
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"


def test_openapi_documents_es_error_statuses() -> None:
    spec = create_app(settings()).openapi()
    for path in ("/indices", "/indices/{name}/profile"):
        assert {"409", "502", "503"} <= set(spec["paths"][path]["get"]["responses"])
    assert "404" in spec["paths"]["/indices/{name}/profile"]["get"]["responses"]
    assert "loaded_span" in spec["components"]["schemas"]["IndexSummary"]["properties"]


def test_indices_503_when_es_down() -> None:
    r = _client(cache=FakeCache(ESConnectionError("boom"))).get("/indices")
    assert r.status_code == 503
    assert r.json() == {"detail": "Elasticsearch unavailable"}


def test_profile_ok_and_404_for_unknown_index() -> None:
    c = _client()
    ok = c.get("/indices/cic-ids2017/profile")
    assert ok.status_code == 200 and ok.json()["doc_count"] == 191033
    missing = c.get("/indices/nope/profile")
    assert missing.status_code == 404
    assert missing.json() == {"detail": "unknown index: nope"}


def test_profile_404_for_unknown_index() -> None:
    assert _client().get("/indices/nope/profile").status_code == 404


def test_profile_503_when_es_down() -> None:
    r = _client(cache=FakeCache(ESConnectionError("boom"))).get("/indices/cic-ids2017/profile")
    assert r.status_code == 503 and r.json() == {"detail": "Elasticsearch unavailable"}


@pytest.mark.parametrize("enabled", [True, False])
def test_models_include_fake_only_when_enabled(enabled: bool) -> None:
    s = settings().model_copy(update={"enable_fake_model": enabled})
    r = _client(s=s).get("/models")
    assert r.status_code == 200
    ids = [m["id"] for m in r.json()]
    assert ("fake" in ids) is enabled
    assert set(r.json()[0]) == {"id", "model", "provider_order"}


def test_ask_ok_returns_result() -> None:
    fake = FakePipeline(_result())
    r = _ask(_client(fake), question="  show bot traffic  ", size=5)
    assert r.status_code == 200
    assert r.json()["status"] == "ok"
    assert fake.calls == [
        {"question": "show bot traffic", "index": "cic-ids2017", "model_id": "fake", "size": 5}
    ]


@pytest.mark.parametrize(
    "result",
    [
        _result(status="failed", stage="parse", error="bad json"),
        _result(status="failed", stage="execute", error="es"),
        _result(status="failed", error="no profile"),
        _result(status="blocked", stage="policy"),
        _result(status="abstained"),
    ],
)
def test_ask_other_outcomes_are_200(result: GenerationResult) -> None:
    r = _ask(_client(FakePipeline(result)))
    assert r.status_code == 200 and r.json()["status"] == result.status


def test_ask_llm_error_returns_502() -> None:
    msg = "OpenRouter 429: rate limited by upstream"
    r = _ask(_client(FakePipeline(_result(status="failed", stage="llm", error=msg))))
    assert r.status_code == 502
    body = r.json()
    assert body["status"] == "failed" and body["stage"] == "llm"
    assert msg in body["error"]


def test_ask_unknown_index_and_model_are_404() -> None:
    r = _ask(_client(FakePipeline(UnknownModelError("unknown model: zzz"))), model_id="zzz")
    assert r.status_code == 404 and r.json() == {"detail": "unknown model: zzz"}
    r = _ask(_client(FakePipeline(UnknownIndexError("x"))), index="nope")
    assert r.status_code == 404 and r.json() == {"detail": "unknown index: nope"}


def test_ask_rejects_empty_and_huge_questions() -> None:
    c = _client()
    assert _ask(c, question="").status_code == 422
    assert _ask(c, question="  ab  ").status_code == 422
    assert _ask(c, question="x" * 2001).status_code == 422
    assert _ask(c, question="x" * 2000).status_code == 200


def test_ask_rejects_bad_size_and_extra_keys_and_missing_fields() -> None:
    c = _client()
    assert _ask(c, size=0).status_code == 422
    assert _ask(c, size=1001).status_code == 422
    assert _ask(c, execute=False).status_code == 422
    assert c.post("/ask", json={"question": "show me bots"}).status_code == 422


def test_ask_size_over_index_policy_is_422() -> None:
    fake = FakePipeline(_result())
    r = _ask(_client(fake), size=1000)  # allowed by CIC policy (max_size 1000)
    assert r.status_code == 200
    # the index policy, not just the schema bound, is enforced
    from _gen_support import cic_cfg

    from es_nl2dsl.api.deps import get_index_configs
    from es_nl2dsl.indices import PolicyConfig

    app = create_app(settings())
    small = cic_cfg().model_copy(update={"policy": PolicyConfig(max_size=50)})
    app.dependency_overrides[get_index_configs] = lambda: [small]
    app.dependency_overrides[get_pipeline] = lambda: fake
    r = _ask(TestClient(app), size=51)
    assert r.status_code == 422 and "50" in r.json()["detail"]


def test_cors_allows_frontend_origin_and_is_configurable() -> None:
    h = {"Origin": "http://localhost:3000", "Access-Control-Request-Method": "POST"}
    r = _client().options("/ask", headers=h)
    assert r.headers["access-control-allow-origin"] == "http://localhost:3000"
    s = settings().model_copy(update={"cors_origins": ["https://ui.example"]})
    r = _client(s=s).options("/ask", headers=h)
    assert "access-control-allow-origin" not in r.headers


def test_openapi_documents_ask_502_and_models() -> None:
    spec = create_app(settings()).openapi()
    ask = spec["paths"]["/ask"]["post"]["responses"]
    assert ask["502"]["content"]["application/json"]["schema"]["$ref"].endswith("GenerationResult")
    assert ask["200"]["content"]["application/json"]["schema"]["$ref"].endswith("GenerationResult")
    for name in ("AskRequest", "IndexSummary", "ModelSummary", "IndexProfile"):
        assert name in spec["components"]["schemas"]


def test_app_factory_does_not_connect_at_creation() -> None:
    # Building the app creates no Elasticsearch client: that happens in the lifespan.
    app = create_app(settings())
    assert not hasattr(app.state, "pipeline")


class _FakeES:
    def __init__(self) -> None:
        self.closed = False

    async def close(self) -> None:
        self.closed = True


def _patch_lifespan(monkeypatch: pytest.MonkeyPatch) -> tuple[_FakeES, list[str], list[bool]]:
    es = _FakeES()
    roles: list[str] = []
    aclosed: list[bool] = []

    def fake_make_client(_s: Settings, role: str) -> _FakeES:
        roles.append(role)
        return es

    async def fake_aclose() -> None:
        aclosed.append(True)

    monkeypatch.setattr("es_nl2dsl.api.app.make_client", fake_make_client)
    monkeypatch.setattr("es_nl2dsl.api.app.aclose_clients", fake_aclose)
    return es, roles, aclosed


def test_lifespan_uses_reader_and_cleans_up(monkeypatch: pytest.MonkeyPatch) -> None:
    es, roles, aclosed = _patch_lifespan(monkeypatch)
    app = create_app(settings())
    with TestClient(app) as c:
        assert roles == ["reader"]
        assert not es.closed and not aclosed
        assert c.get("/health").status_code == 200
        assert app.state.pipeline is not None and app.state.profile_cache is not None
    assert es.closed
    assert aclosed == [True]


def test_lifespan_closes_es_if_construction_fails(monkeypatch: pytest.MonkeyPatch) -> None:
    es, _, aclosed = _patch_lifespan(monkeypatch)

    def boom(*_a: Any, **_k: Any) -> None:
        raise RuntimeError("ctor failed")

    monkeypatch.setattr("es_nl2dsl.api.app.Pipeline", boom)
    with pytest.raises(RuntimeError, match="ctor failed"), TestClient(create_app(settings())):
        pass
    assert es.closed and aclosed == [True]
