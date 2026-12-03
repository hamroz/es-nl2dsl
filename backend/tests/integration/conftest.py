from __future__ import annotations

import time
from collections.abc import AsyncIterator, Iterator
from pathlib import Path

import httpx
import pytest
import pytest_asyncio
from elasticsearch import AsyncElasticsearch
from pydantic import SecretStr
from testcontainers.core.container import DockerContainer

from es_nl2dsl.config import Settings
from es_nl2dsl.es.client import make_client
from es_nl2dsl.es.setup import ensure_setup
from es_nl2dsl.indices import IndexConfig, list_index_configs
from es_nl2dsl.ingest.cic import ingest_csv

ES_IMAGE = "docker.elastic.co/elasticsearch/elasticsearch:9.5.7"
ADMIN_PASSWORD = "test-admin-pw"
READER_PASSWORD = "test-reader-pw"


def _wait_for_cluster(url: str, timeout_s: float = 240) -> None:
    deadline = time.monotonic() + timeout_s
    while time.monotonic() < deadline:
        try:
            auth = ("elastic", ADMIN_PASSWORD)
            r = httpx.get(f"{url}/_cluster/health", auth=auth, timeout=5)
            healthy = r.status_code == 200 and r.json().get("status") in ("yellow", "green")
            # The .security index initialises after the cluster turns yellow; wait for it too.
            if healthy and httpx.get(f"{url}/_security/role", auth=auth, timeout=5).is_success:
                return
        except httpx.HTTPError:
            pass
        time.sleep(2)
    raise TimeoutError("Elasticsearch container did not become healthy")


@pytest.fixture(scope="session")
def es_container() -> Iterator[str]:
    container = (
        DockerContainer(ES_IMAGE)
        .with_env("discovery.type", "single-node")
        .with_env("xpack.security.enabled", "true")
        .with_env("xpack.security.http.ssl.enabled", "false")
        .with_env("ELASTIC_PASSWORD", ADMIN_PASSWORD)
        .with_env("ES_JAVA_OPTS", "-Xms1g -Xmx1g")
        .with_exposed_ports(9200)
    )
    with container:
        url = f"http://{container.get_container_host_ip()}:{container.get_exposed_port(9200)}"
        _wait_for_cluster(url)
        yield url


@pytest.fixture(scope="session")
def settings(es_container: str) -> Settings:
    return Settings(
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_url=es_container,
        es_admin_password=SecretStr(ADMIN_PASSWORD),
        es_reader_password=SecretStr(READER_PASSWORD),
    )


@pytest.fixture(scope="session")
def configs(settings: Settings) -> list[IndexConfig]:
    return list_index_configs(settings)


@pytest_asyncio.fixture
async def es_admin(settings: Settings) -> AsyncIterator[AsyncElasticsearch]:
    client = make_client(settings, "admin")
    yield client
    await client.close()


@pytest_asyncio.fixture
async def es_reader(
    settings: Settings, es_admin: AsyncElasticsearch, configs: list[IndexConfig]
) -> AsyncIterator[AsyncElasticsearch]:
    await ensure_setup(es_admin, settings, configs)
    client = make_client(settings, "reader")
    yield client
    await client.close()


CIC_FIXTURE = Path(__file__).resolve().parents[3] / "data" / "fixtures" / "cic_fixture.csv"


@pytest_asyncio.fixture
async def cic_index(es_admin: AsyncElasticsearch, es_reader: AsyncElasticsearch) -> str:
    """Fresh `cic-ids2017` index holding the 3000-row fixture (ingested as admin)."""
    name = "cic-ids2017"
    await es_admin.indices.delete(index=name, ignore_unavailable=True)
    await ingest_csv(es_admin, [CIC_FIXTURE], name)
    await es_admin.indices.refresh(index=name)
    return name
