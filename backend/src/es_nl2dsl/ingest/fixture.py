from __future__ import annotations

import csv
import random
from datetime import datetime, timedelta
from pathlib import Path

# The column header of the original CIC-IDS2017 CSV files, including their stray spaces.
HEADER_LINE = (
    "Flow ID, Source IP, Source Port, Destination IP, Destination Port, Protocol,"
    " Timestamp, Flow Duration, Total Fwd Packets, Total Backward Packets,"
    "Total Length of Fwd Packets, Total Length of Bwd Packets, Fwd Packet Length Max,"
    " Fwd Packet Length Min, Fwd Packet Length Mean, Fwd Packet Length Std,"
    "Bwd Packet Length Max, Bwd Packet Length Min, Bwd Packet Length Mean,"
    " Bwd Packet Length Std,Flow Bytes/s, Flow Packets/s, Flow IAT Mean, Flow IAT Std,"
    " Flow IAT Max, Flow IAT Min,Fwd IAT Total, Fwd IAT Mean, Fwd IAT Std, Fwd IAT Max,"
    " Fwd IAT Min,Bwd IAT Total, Bwd IAT Mean, Bwd IAT Std, Bwd IAT Max, Bwd IAT Min,"
    "Fwd PSH Flags, Bwd PSH Flags, Fwd URG Flags, Bwd URG Flags, Fwd Header Length,"
    " Bwd Header Length,Fwd Packets/s, Bwd Packets/s, Min Packet Length,"
    " Max Packet Length, Packet Length Mean, Packet Length Std, Packet Length Variance,"
    "FIN Flag Count, SYN Flag Count, RST Flag Count, PSH Flag Count, ACK Flag Count,"
    " URG Flag Count, CWE Flag Count, ECE Flag Count, Down/Up Ratio, Average Packet Size,"
    " Avg Fwd Segment Size, Avg Bwd Segment Size, Fwd Header Length,Fwd Avg Bytes/Bulk,"
    " Fwd Avg Packets/Bulk, Fwd Avg Bulk Rate, Bwd Avg Bytes/Bulk, Bwd Avg Packets/Bulk,"
    "Bwd Avg Bulk Rate,Subflow Fwd Packets, Subflow Fwd Bytes, Subflow Bwd Packets,"
    " Subflow Bwd Bytes,Init_Win_bytes_forward, Init_Win_bytes_backward,"
    " act_data_pkt_fwd, min_seg_size_forward,Active Mean, Active Std, Active Max,"
    " Active Min,Idle Mean, Idle Std, Idle Max, Idle Min, Label"
)

HEADER = HEADER_LINE.split(",")

_INTERNAL = [f"192.168.10.{n}" for n in (5, 8, 9, 12, 14, 15, 16, 17, 19, 25, 50)]
_SERVER = "192.168.10.50"
_DNS = "192.168.10.3"
_EXTERNAL = [
    "205.174.165.73",
    "172.16.0.1",
    "8.8.8.8",
    "13.107.4.50",
    "31.13.71.36",
    "52.84.150.12",
    "104.16.25.34",
    "151.101.1.69",
    "172.217.10.14",
    "216.58.192.3",
]
_ATTACK_WEIGHTS = {
    "BENIGN": 0.70,
    "DDoS": 0.08,
    "PortScan": 0.08,
    "DoS Hulk": 0.05,
    "Bot": 0.04,
    "FTP-Patator": 0.025,
    "SSH-Patator": 0.025,
}
_BENIGN_SERVICES = [(443, 6), (80, 6), (53, 17), (123, 17), (22, 6), (8080, 6), (445, 6)]


def _flow(rng: random.Random, attack: str) -> tuple[str, int, str, int, int]:
    """Return (src_ip, src_port, dst_ip, dst_port, protocol number) for one flow."""
    sport = rng.randint(1024, 65535)
    if attack == "BENIGN":
        dport, proto = rng.choice(_BENIGN_SERVICES)
        src = rng.choice(_INTERNAL)
        dst = _DNS if dport == 53 else rng.choice(_EXTERNAL + _INTERNAL)
        return src, sport, dst, dport, proto
    if attack == "Bot":
        return rng.choice(_INTERNAL[:5]), sport, "205.174.165.73", 8080, 6
    attacker = "172.16.0.1"
    if attack == "PortScan":
        return attacker, sport, _SERVER, rng.choice([21, 22, 23, 25, 80, 110, 443, 3389, 8080]), 6
    dport = {"DDoS": 80, "DoS Hulk": 80, "FTP-Patator": 21, "SSH-Patator": 22}[attack]
    return attacker, sport, _SERVER, dport, 6


def _stats(rng: random.Random, attack: str, proto: int) -> dict[str, str]:
    """Plausible numeric columns; Infinity appears when a flow has zero duration."""
    if attack == "PortScan":
        fwd, bwd, out, back = 1, 0, rng.randint(0, 6), 0
    elif attack == "BENIGN":
        fwd, bwd = rng.randint(1, 30), rng.randint(0, 30)
        out, back = fwd * rng.randint(20, 600), bwd * rng.randint(20, 1400)
    else:
        fwd, bwd = rng.randint(2, 12), rng.randint(0, 8)
        out, back = fwd * rng.randint(0, 80), bwd * rng.randint(0, 300)
    duration = 0 if rng.random() < 0.02 else rng.randint(1, 5_000_000)
    total = out + back
    packets = fwd + bwd
    if duration == 0:
        bytes_s = packets_s = "Infinity" if total else "NaN"
    else:
        bytes_s = f"{total / duration * 1e6:.4f}"
        packets_s = f"{packets / duration * 1e6:.4f}"
    flags = {"FIN": 0, "SYN": 0, "RST": 0, "PSH": 0, "ACK": 0, "URG": 0}
    if proto == 6:
        flags["SYN"] = 1
        flags["ACK"] = int(bwd > 0)
        flags["FIN"] = int(attack == "BENIGN" and rng.random() < 0.5)
        flags["RST"] = int(attack == "PortScan")
        flags["PSH"] = int(out > 0 and attack != "PortScan")
    longest = max(out, back) // max(packets, 1)
    return {
        "Flow Duration": str(duration),
        "Total Fwd Packets": str(fwd),
        "Total Backward Packets": str(bwd),
        "Total Length of Fwd Packets": str(out),
        "Total Length of Bwd Packets": str(back),
        "Flow Bytes/s": bytes_s,
        "Flow Packets/s": packets_s,
        "Min Packet Length": "0",
        "Max Packet Length": str(longest),
        "Packet Length Mean": f"{total / max(packets, 1):.2f}",
        "Packet Length Std": f"{longest / 2:.2f}",
        **{f"{name} Flag Count": str(value) for name, value in flags.items()},
    }


def _local_timestamp(day: int, seconds: int) -> str:
    """Local capture time as the original files write it (12-hour clock after noon)."""
    local = datetime(2017, 7, 3 + day) + timedelta(hours=8, seconds=seconds)
    if local.hour > 12:
        local -= timedelta(hours=12)
    if day < 2:
        return local.strftime("%d/%m/%Y %H:%M:%S")
    return f"{local.day}/{local.month}/{local.year} {local.hour}:{local.minute:02d}"


def generate_fixture(path: Path, rows: int = 3000, seed: int = 7) -> None:
    """Write a deterministic synthetic CSV in the original CIC-IDS2017 format."""
    rng = random.Random(seed)
    attacks = rng.choices(list(_ATTACK_WEIGHTS), weights=list(_ATTACK_WEIGHTS.values()), k=rows)
    # Every attack type appears even in small samples.
    for i, attack in enumerate(
        a for a in _ATTACK_WEIGHTS if a not in attacks[: len(_ATTACK_WEIGHTS)]
    ):
        attacks[i] = attack
    moments = sorted((rng.randint(0, 4), rng.randint(0, 10 * 3600 - 1)) for _ in range(rows))
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="latin-1", newline="") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(HEADER)
        for attack, (day, seconds) in zip(attacks, moments, strict=True):
            src, sport, dst, dport, proto = _flow(rng, attack)
            values = {
                "Flow ID": f"{dst}-{src}-{dport}-{sport}-{proto}",
                "Source IP": src,
                "Source Port": str(sport),
                "Destination IP": dst,
                "Destination Port": str(dport),
                "Protocol": str(proto),
                "Timestamp": _local_timestamp(day, seconds),
                "Label": attack,
                **_stats(rng, attack, proto),
            }
            writer.writerow([values.get(name.strip(), "0") for name in HEADER])
