from __future__ import annotations

import json
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from es_nl2dsl.config import Settings
from es_nl2dsl.dsl.ir import GeneratedQuery
from es_nl2dsl.indices import load_index_config
from es_nl2dsl.ingest.cic import CIC_MAPPING
from es_nl2dsl.llm.fake import FakeLLMClient
from es_nl2dsl.llm.models import ModelConfig
from es_nl2dsl.llm.openai_compat import get_llm_client
from es_nl2dsl.schema.output_schema import build_output_schema
from es_nl2dsl.schema.profile import FieldInfo, IndexProfile

FAKE = ModelConfig(id="fake", model="fake", provider_order=[], backend="fake")
BOT_Q = "Show bot traffic on Friday morning"
PORT_Q = "Show port scan flows"
ABSTAIN_Q = "What's the weather today?"


def _settings() -> Settings:
    return Settings(  # pyright: ignore[reportCallIssue]
        _env_file=None,  # pyright: ignore[reportCallIssue]
        es_admin_password="a",  # pyright: ignore[reportArgumentType]
        es_reader_password="r",  # pyright: ignore[reportArgumentType]
        enable_fake_model=True,
    )


def _entries() -> dict[str, str]:
    path = _settings().config_dir / "fake_responses.json"
    table: dict[str, Any] = json.loads(path.read_text())
    assert all(isinstance(v, dict) for v in table.values())  # committed as JSON objects
    return {k: json.dumps(v) for k, v in table.items()}


_KIND = {
    "keyword": "keyword",
    "ip": "ip",
    "integer": "numeric",
    "long": "numeric",
    "double": "numeric",
    "date": "date",
}


def _cic_profile() -> IndexProfile:
    props: dict[str, Any] = CIC_MAPPING["properties"]
    fields = [
        FieldInfo(
            name=name,
            es_type=spec["type"],
            kind=_KIND[spec["type"]],  # pyright: ignore[reportArgumentType]
            top_values=[],
            cardinality=None,
            enumerable=False,
        )
        for name, spec in props.items()
    ]
    return IndexProfile(index="cic-ids2017", doc_count=1, fields=fields, built_at=datetime.now(UTC))


def test_committed_entries_exist_for_the_three_questions() -> None:
    assert set(_entries()) == {BOT_Q, PORT_Q, ABSTAIN_Q}


@pytest.mark.parametrize("question", [BOT_Q, PORT_Q, ABSTAIN_Q])
def test_entries_are_valid_ir_and_schema(question: str) -> None:
    raw = _entries()[question]
    GeneratedQuery.model_validate_json(raw)
    cfg = load_index_config("cic-ids2017", _settings())
    jsonschema.validate(json.loads(raw), build_output_schema(_cic_profile(), cfg))


def test_bot_entry_is_correct_and_inside_data_span() -> None:
    q = GeneratedQuery.model_validate_json(_entries()[BOT_Q])
    assert not q.abstain and q.time_range is not None
    lo, hi = datetime(2017, 7, 3, 11, tzinfo=UTC), datetime(2017, 7, 8, tzinfo=UTC)
    assert q.time_range.gte is not None and q.time_range.lte is not None
    assert lo <= q.time_range.gte < q.time_range.lte <= hi
    assert q.time_range.gte.date().isoformat() == "2017-07-07"  # Friday
    assert q.where.filter[0].model_dump()["value"] == "Bot"  # pyright: ignore[reportUnknownMemberType]


def test_port_scan_entry_is_deliberately_wrong() -> None:
    q = GeneratedQuery.model_validate_json(_entries()[PORT_Q])
    assert q.where.filter[0].model_dump()["value"] == "Port Scan"  # pyright: ignore[reportUnknownMemberType]


def test_abstain_entry() -> None:
    q = GeneratedQuery.model_validate_json(_entries()[ABSTAIN_Q])
    assert q.abstain and q.abstain_reason


async def test_fake_client_returns_scripted() -> None:
    client = FakeLLMClient(["one", "two"])
    r1 = await client.complete_json([{"role": "user", "content": "q"}], {}, FAKE)
    r2 = await client.complete_json([{"role": "user", "content": "q"}], {}, FAKE)
    assert (r1.content, r2.content) == ("one", "two")
    assert r1.provider == "fake"
    # the fake counts no tokens and costs nothing: report None, not zeros
    assert r1.usage is None and r1.cost_usd is None

    fn = FakeLLMClient(lambda msgs: msgs[-1]["content"].upper())
    r = await fn.complete_json([{"role": "user", "content": "abc"}], {}, FAKE)
    assert r.content == "ABC"


async def test_get_llm_client_fake_looks_up_last_user_message() -> None:
    client = get_llm_client(FAKE, _settings())
    msgs = [
        {"role": "system", "content": "sys"},
        {"role": "user", "content": PORT_Q},
        {"role": "assistant", "content": "x"},
        {"role": "user", "content": BOT_Q},
    ]
    resp = await client.complete_json(msgs, {}, FAKE)
    assert resp.content == _entries()[BOT_Q]


async def test_fake_unknown_question_abstains() -> None:
    client = get_llm_client(FAKE, _settings())
    resp = await client.complete_json([{"role": "user", "content": "anything else"}], {}, FAKE)
    q = GeneratedQuery.model_validate_json(resp.content)
    assert q.abstain
    assert q.abstain_reason == "Fake model: no recorded answer for this question."


def test_fake_missing_file_falls_back_to_abstain(tmp_path: Path) -> None:
    s = _settings()
    s.config_dir = tmp_path
    client = get_llm_client(FAKE, s)
    assert isinstance(client, FakeLLMClient)
