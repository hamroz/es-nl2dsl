from __future__ import annotations

import csv
from datetime import UTC, datetime
from pathlib import Path

import pytest

from es_nl2dsl.ingest.cic import MalformedRowError, iter_docs, parse_row, parse_timestamp
from es_nl2dsl.ingest.fixture import generate_fixture

DEFAULTS: dict[str, str] = {
    "Flow ID": "192.168.10.50-172.16.0.1-80-54000-6",
    "Source IP": "172.16.0.1",
    "Source Port": "54000",
    "Destination IP": "192.168.10.50",
    "Destination Port": "80",
    "Protocol": "6",
    "Timestamp": "7/7/2017 9:15",
    "Flow Duration": "1200",
    "Total Fwd Packets": "3",
    "Total Backward Packets": "2",
    "Total Length of Fwd Packets": "120",
    "Total Length of Bwd Packets": "340",
    "Flow Bytes/s": "383333.3",
    "Flow Packets/s": "4166.6",
    "FIN Flag Count": "0",
    "SYN Flag Count": "1",
    "RST Flag Count": "0",
    "PSH Flag Count": "1",
    "ACK Flag Count": "1",
    "URG Flag Count": "0",
    "Min Packet Length": "0",
    "Max Packet Length": "300",
    "Packet Length Mean": "70.5",
    "Packet Length Std": "110.2",
    "Label": "BENIGN",
}


def row(**overrides: str) -> dict[str, str]:
    return {**DEFAULTS, **overrides}


def test_morning_timestamp_to_utc() -> None:
    assert parse_timestamp("7/7/2017 9:15") == datetime(2017, 7, 7, 12, 15, tzinfo=UTC)


def test_afternoon_12h_quirk() -> None:
    assert parse_timestamp("7/7/2017 3:30") == datetime(2017, 7, 7, 18, 30, tzinfo=UTC)


def test_seconds_format() -> None:
    assert parse_timestamp("03/07/2017 08:55:58") == datetime(2017, 7, 3, 11, 55, 58, tzinfo=UTC)


def test_protocol_mapping() -> None:
    assert parse_row(row(Protocol="6"))["protocol"] == "tcp"  # type: ignore[index]
    assert parse_row(row(Protocol="17"))["protocol"] == "udp"  # type: ignore[index]
    assert parse_row(row(Protocol="1"))["protocol"] == "icmp"  # type: ignore[index]
    assert parse_row(row(Protocol="0"))["protocol"] == "hopopt"  # type: ignore[index]
    assert parse_row(row(Protocol="47"))["protocol"] == "47"  # type: ignore[index]


def test_label_normalization() -> None:
    d = parse_row(row(Label="Web Attack \x96 Brute Force"))
    assert d is not None
    assert d["attack_type"] == "Web Attack - Brute Force" and d["label"] == "attack"


def test_benign_label() -> None:
    d = parse_row(row())
    assert d is not None and d["label"] == "benign" and d["attack_type"] == "BENIGN"


def test_infinity_dropped() -> None:
    d = parse_row(row(**{"Flow Bytes/s": "Infinity", "Flow Packets/s": "NaN"}))
    assert d is not None
    assert "flow_bytes_per_s" not in d and "flow_packets_per_s" not in d
    assert d["fwd_packets"] == 3


def test_blank_row_skipped() -> None:
    assert parse_row(row(**{"Flow ID": ""})) is None


def test_core_fields() -> None:
    d = parse_row(row())
    assert d is not None
    assert d["@timestamp"] == "2017-07-07T12:15:00+00:00"
    assert (d["src_ip"], d["src_port"], d["dst_ip"], d["dst_port"]) == (
        "172.16.0.1",
        54000,
        "192.168.10.50",
        80,
    )
    assert d["bytes_out"] == 120 and d["bytes_in"] == 340
    assert d["pkt_len_mean"] == 70.5 and d["syn_flag_count"] == 1


def test_doc_ids_deterministic(tmp_path: Path) -> None:
    path = tmp_path / "fixture.csv"
    generate_fixture(path, rows=200)
    first = [doc_id for doc_id, _ in iter_docs(path)]
    second = [doc_id for doc_id, _ in iter_docs(path)]
    assert first == second
    assert len(set(first)) == len(first)


def test_fixture_is_deterministic(tmp_path: Path) -> None:
    a, b = tmp_path / "a.csv", tmp_path / "b.csv"
    generate_fixture(a, rows=100, seed=7)
    generate_fixture(b, rows=100, seed=7)
    assert a.read_bytes() == b.read_bytes()


def test_fixture_is_parseable(tmp_path: Path) -> None:
    path = tmp_path / "fixture.csv"
    generate_fixture(path, rows=1500)
    with path.open(encoding="latin-1", newline="") as f:
        header = next(csv.reader(f))
    assert header[1] == " Source IP"  # original CIC format, leading space kept
    docs = [doc for _, doc in iter_docs(path)]
    assert len(docs) == 1500
    days = {doc["@timestamp"][:10] for doc in docs}
    assert days == {"2017-07-03", "2017-07-04", "2017-07-05", "2017-07-06", "2017-07-07"}
    attacks = {doc["attack_type"] for doc in docs}
    assert {"BENIGN", "DDoS", "PortScan", "Bot", "DoS Hulk"} <= attacks
    assert any("flow_bytes_per_s" not in doc for doc in docs)  # Infinity rows


def test_malformed_row_error_names_file_and_row(tmp_path: Path) -> None:
    path = tmp_path / "bad.csv"
    generate_fixture(path, rows=50)
    lines = path.read_text(encoding="latin-1").splitlines()
    cells = lines[3].split(",")
    cells[6] = "not-a-timestamp"  # " Timestamp" column
    lines[3] = ",".join(cells)
    path.write_text("\n".join(lines) + "\n", encoding="latin-1")
    with pytest.raises(MalformedRowError) as exc:
        list(iter_docs(path))
    assert "bad.csv" in str(exc.value) and "row 4" in str(exc.value)
