from __future__ import annotations

import pytest
from _gen_support import settings
from fastapi.testclient import TestClient

from es_nl2dsl.api.app import create_app


@pytest.fixture
def client() -> TestClient:
    return TestClient(create_app(settings()))


def test_health(client: TestClient) -> None:
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"
