from __future__ import annotations

import csv
import hashlib
import logging
import math
import re
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any, cast

from elasticsearch import AsyncElasticsearch
from elasticsearch.helpers import async_bulk
from pydantic import BaseModel

logger = logging.getLogger(__name__)

_INT_FIELDS = {
    "src_port": "Source Port",
    "dst_port": "Destination Port",
    "fin_flag_count": "FIN Flag Count",
    "syn_flag_count": "SYN Flag Count",
    "rst_flag_count": "RST Flag Count",
    "psh_flag_count": "PSH Flag Count",
    "ack_flag_count": "ACK Flag Count",
    "urg_flag_count": "URG Flag Count",
}
_LONG_FIELDS = {
    "flow_duration_us": "Flow Duration",
    "fwd_packets": "Total Fwd Packets",
    "bwd_packets": "Total Backward Packets",
    "bytes_out": "Total Length of Fwd Packets",
    "bytes_in": "Total Length of Bwd Packets",
}
_DOUBLE_FIELDS = {
    "flow_bytes_per_s": "Flow Bytes/s",
    "flow_packets_per_s": "Flow Packets/s",
    "pkt_len_min": "Min Packet Length",
    "pkt_len_max": "Max Packet Length",
    "pkt_len_mean": "Packet Length Mean",
    "pkt_len_std": "Packet Length Std",
}

CIC_MAPPING: dict[str, Any] = {
    "properties": {
        "flow_id": {"type": "keyword"},
        "src_ip": {"type": "ip"},
        "src_port": {"type": "integer"},
        "dst_ip": {"type": "ip"},
        "dst_port": {"type": "integer"},
        "protocol": {"type": "keyword"},
        "@timestamp": {"type": "date"},
        **{name: {"type": "long"} for name in _LONG_FIELDS},
        "flow_bytes_per_s": {"type": "double"},
        "flow_packets_per_s": {"type": "double"},
        **{name: {"type": "integer"} for name in _INT_FIELDS if name.endswith("_flag_count")},
        "pkt_len_min": {"type": "double"},
        "pkt_len_max": {"type": "double"},
        "pkt_len_mean": {"type": "double"},
        "pkt_len_std": {"type": "double"},
        "attack_type": {"type": "keyword"},
        "label": {"type": "keyword"},
    }
}

_PROTOCOLS = {"6": "tcp", "17": "udp", "1": "icmp", "0": "hopopt"}
_TIMESTAMP_FORMATS = ("%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M")
_LOCAL_UTC_OFFSET = timedelta(hours=3)  # capture clock is UTC-3


class MalformedRowError(ValueError):
    """A CSV row that cannot be parsed; the message names the file and row number."""


class IngestStats(BaseModel):
    read: int = 0
    indexed: int = 0
    skipped: int = 0
    errors: int = 0


def parse_timestamp(raw: str) -> datetime:
    """Parse a CIC local timestamp into UTC (see the quirks pinned in the plan)."""
    text = raw.strip()
    for fmt in _TIMESTAMP_FORMATS:
        try:
            local = datetime.strptime(text, fmt)
            break
        except ValueError:
            continue
    else:
        raise ValueError(f"unrecognised CIC timestamp: {raw!r}")
    if 1 <= local.hour <= 7:  # 12-hour clock without AM/PM in the afternoon files
        local += timedelta(hours=12)
    return (local + _LOCAL_UTC_OFFSET).replace(tzinfo=UTC)


def _number(raw: str | None) -> float | None:
    """Parse a numeric cell; Infinity, inf, NaN and blanks give None."""
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


def normalize_label(raw: str) -> str:
    return re.sub(r" +", " ", raw.replace("\x96", "-").replace("\u2013", "-")).strip()


def parse_row(row: dict[str, str]) -> dict[str, Any] | None:
    """Convert one CIC row (whitespace-stripped headers) to a document; None means skip."""
    flow_id = (row.get("Flow ID") or "").strip()
    if not flow_id:
        return None
    doc: dict[str, Any] = {
        "flow_id": flow_id,
        "src_ip": (row.get("Source IP") or "").strip(),
        "dst_ip": (row.get("Destination IP") or "").strip(),
        "@timestamp": parse_timestamp(row["Timestamp"]).isoformat(),
    }
    proto = (row.get("Protocol") or "").strip()
    if proto:
        doc["protocol"] = _PROTOCOLS.get(proto, proto)
    for fields, convert in ((_INT_FIELDS, int), (_LONG_FIELDS, int), (_DOUBLE_FIELDS, float)):
        for name, column in fields.items():
            value = _number(row.get(column))
            if value is not None:
                doc[name] = convert(value)
    attack = normalize_label(row.get("Label") or "")
    doc["attack_type"] = attack
    doc["label"] = "benign" if attack == "BENIGN" else "attack"
    return doc


def _doc_id(doc: dict[str, Any], index: int) -> str:
    parts = [
        doc["flow_id"],
        doc["@timestamp"],
        doc.get("src_port", ""),
        doc.get("dst_port", ""),
        doc.get("bytes_out", ""),
        doc.get("bytes_in", ""),
        index,
    ]
    return hashlib.sha1("|".join(str(p) for p in parts).encode()).hexdigest()


def _iter_rows(path: Path) -> Iterator[tuple[str, dict[str, Any] | None]]:
    """Yield (doc_id, doc) for every data row; doc is None for skipped rows."""
    with path.open(encoding="latin-1", newline="") as f:
        reader = csv.reader(f)
        header = [h.strip() for h in next(reader)]
        for index, values in enumerate(reader):
            try:
                doc = parse_row(dict(zip(header, values, strict=False)))
            except (KeyError, ValueError, OverflowError) as e:
                # reader.line_num counts the header as row 1
                raise MalformedRowError(
                    f"{path.name}: row {reader.line_num}: malformed row ({e!r})"
                ) from e
            yield (_doc_id(doc, index), doc) if doc else ("", None)


def iter_docs(path: Path) -> Iterator[tuple[str, dict[str, Any]]]:
    for doc_id, doc in _iter_rows(path):
        if doc is not None:
            yield doc_id, doc


async def ingest_csv(
    es_admin: AsyncElasticsearch, paths: list[Path], index: str, chunk_size: int = 5000
) -> IngestStats:
    stats = IngestStats()

    def actions() -> Iterator[dict[str, Any]]:
        for path in paths:
            for doc_id, doc in _iter_rows(path):
                stats.read += 1
                if doc is None:
                    stats.skipped += 1
                    continue
                yield {"_op_type": "index", "_index": index, "_id": doc_id, "_source": doc}

    ok, raw_failures = await async_bulk(
        es_admin, actions(), chunk_size=chunk_size, raise_on_error=False
    )
    failures = cast(list[Any], raw_failures)  # stubs type the 2nd item as int | list
    stats.indexed, stats.errors = ok, len(failures)
    for failure in failures[:5]:
        logger.warning("bulk failure: %s", failure)
    logger.info("ingested into %s: %s", index, stats.model_dump())
    return stats
