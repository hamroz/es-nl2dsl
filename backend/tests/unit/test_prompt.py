from __future__ import annotations

from _gen_support import cic_cfg, profile

from es_nl2dsl.generation.prompt import build_messages


def test_prompt_contains_reference_now_and_enumerable_values() -> None:
    msgs = build_messages("Which hosts talked to 1.2.3.4?", profile(), cic_cfg())
    assert [m["role"] for m in msgs] == ["system", "user"]
    assert msgs[1]["content"] == "Which hosts talked to 1.2.3.4?"
    system = msgs[0]["content"]
    cfg = cic_cfg()
    assert cfg.description.split()[0] in system
    assert (
        "The current date for this dataset is Friday 07 July 2017 21:00 UTC. "
        "Resolve relative times like 'yesterday' against it." in system
    )
    assert (
        "Leave time_range null if the question gives no time; "
        "the system will apply the full data range." in system
    )
    assert (
        "If the question cannot be answered from these fields, set abstain=true "
        "and explain in abstain_reason." in system
    )
    # enumerable field: every value, with the config note
    assert (
        "attack_type (keyword): original CIC label, e.g. BENIGN, DDoS, PortScan, Bot; "
        "values: BENIGN, Bot, PortScan" in system
    )
    # non-enumerable field: top values, labelled as such
    assert (
        "src_ip (ip): IP address of the flow initiator (source); top values: 172.16.0.1" in system
    )
    # no values at all: no values clause
    assert "dst_port (numeric): destination port number (identifies the service" in system
    assert "ssh)\n" in system  # nothing follows the note
    # output rules
    assert "`filter`" in system and "`should`" in system and "minimum_should_match" in system
    assert "CIDR" in system and "`term`" in system


def test_field_without_note_omits_note_part() -> None:
    cfg = cic_cfg().model_copy(update={"field_notes": {}})
    system = build_messages("q", profile(), cfg)[0]["content"]
    assert "- dst_port (numeric)\n" in system
    assert "- attack_type (keyword); values: BENIGN, Bot, PortScan" in system


def test_prompt_tells_the_model_the_capture_local_offset() -> None:
    system = build_messages("Show bot traffic on Friday morning", profile(), cic_cfg())[0][
        "content"
    ]
    assert (
        "Analysts usually mean capture-local time (UTC-03:00) when they say morning/afternoon "
        "or give clock times without a zone; convert to UTC for time_range "
        "(for example, 09:00 local is 12:00 UTC)." in system
    )


def test_prompt_without_local_offset_has_no_local_time_rule() -> None:
    cfg = cic_cfg().model_copy(update={"local_utc_offset": None})
    system = build_messages("q", profile(), cfg)[0]["content"]
    assert "capture-local" not in system


def test_local_offset_example_handles_positive_offsets() -> None:
    cfg = cic_cfg().model_copy(update={"local_utc_offset": "+05:30"})
    system = build_messages("q", profile(), cfg)[0]["content"]
    assert "(UTC+05:30)" in system and "09:00 local is 03:30 UTC" in system
