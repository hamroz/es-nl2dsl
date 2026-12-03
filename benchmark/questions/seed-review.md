# Seed set review (`seed.jsonl`)

Please read these 10 question/gold pairs before the first real benchmark run (spec §5.6:
every pair is reviewed by Hamroz before it is used).

- **Index:** `cic-ids2017`, the real Friday 7 July 2017 data: 191,033 flows,
  stamped 11:59 to 15:59 UTC (minute resolution).
  Labels are only `BENIGN` (189,067) and `Bot` (1,966).
- **Hits:** the counts below come from `es-nl2dsl bench check benchmark/questions/seed.jsonl`,
  run as the reader user on 3 Dec 2026. All 10 items passed: each gold query passes
  `validate_query` and matches 1 to 10,000 documents.
- **Split:** every item is `dev`.

| id | question | gold, in plain English | hits | notes and assumptions |
|---|---|---|---:|---|
| seed-001 | Show me every flow labelled as an attack. | `label` is `attack` | 1,966 | Same set as `attack_type` = `Bot`, the only attack in this data. Either answer scores full marks on results. Only the `label` form gets the structure match. |
| seed-002 | Show all traffic from 192.168.10.8 to 205.174.165.73. | `src_ip` 192.168.10.8 and `dst_ip` 205.174.165.73 | 271 | One direction only (initiator → responder). Every one of these flows is labelled Bot. 205.174.165.73 is the Bot C&C address. |
| seed-003 | Which connections went to port 8080? | `dst_port` 8080 | 1,261 | Destination port only. `src_port` 8080 has a further 705 flows (C&C replies started from 205.174.165.73), which are not part of the gold. |
| seed-004 | Find UDP flows where the initiating host sent more than 5,000 bytes. | `protocol` udp and `bytes_out` > 5000 | 55 | `bytes_out` is the bytes sent by the initiator. Strictly greater than. Mostly NetBIOS (137, 138), mDNS and SSDP. |
| seed-005 | Show DNS traffic (port 53) from the 192.168.10.0/24 network between 13:00 and 13:10 UTC on 7 July 2017. | `src_ip` in 192.168.10.0/24 (CIDR term), `dst_port` 53, time 13:00:00Z to 13:10:00Z inclusive | 7,795 | The window is needed: the whole day has 90,277 such flows, over the 10,000 limit. Timestamps are per minute, so the inclusive end takes in flows stamped 13:10. "DNS" means port 53 only. 2 of the day's DNS flows are TCP, so adding `protocol: udp` could change the set slightly. |
| seed-006 | Show SSH traffic. | `dst_port` 22 | 1,004 | Destination port only. `src_port` 22 has a further 465 flows (server-side replies recorded as separate flows), which are not part of the gold. A model that ORs both ports gets partial credit. |
| seed-007 | Show web traffic (HTTP or HTTPS) between 12:00 and 13:00 UTC on 7 July 2017 where the flow lasted longer than one minute. | `dst_port` 80 or 443, `flow_duration_us` > 60,000,000, time 12:00:00Z to 13:00:00Z inclusive | 4,919 | `flow_duration_us` is in microseconds, so 1 minute = 60,000,000. The window is needed: over the whole day this matches 16,126 flows. CIC caps flows at about 120 s, so "longer than N seconds" without a window stays above 10,000 until N is about 115 s. |
| seed-008 | Show bot activity coming from 192.168.10.15. | `attack_type` Bot and `src_ip` 192.168.10.15 | 371 | "coming from" = source. 192.168.10.15 is the busiest infected host. As destination it appears in 209 further Bot flows, which are not part of the gold. |
| seed-009 | List flows to 192.168.10.5 that had a SYN flag but no FIN flag. | `dst_ip` 192.168.10.5, `syn_flag_count` > 0, `fin_flag_count` = 0 | 1,448 | **Adapted from the legacy scenario.** The original was "SYN but no ACK", which matches 0 flows here: all 9,736 SYN-flagged flows also have ACK = 1. In this data no SYN flow has FIN set either, so "no FIN" removes nothing. A model that drops it still gets a perfect result-set score, just not the structure match. Please decide whether to keep this item or swap in a different intent. |
| seed-010 | Which user account logged in to 192.168.10.50? | abstain (no gold query) | – | The index has no user, login, process or URL fields; it holds flow records only. The right answer is to abstain. |

## Time wording

The capture's local time is UTC−3, but everything is stored in UTC. To keep gold answers
unambiguous:

- 8 of the 10 items have no time phrase. For both gold and prediction the default window then
  applies: the whole data span, 2017-07-03T11:00Z to 2017-07-08T00:00Z.
- The 2 items that need a window (seed-005 and seed-007) give it explicitly in UTC.
- No item says "Friday morning". The prompt's `reference_now` is local end-of-Friday
  (2017-07-07T21:00Z), and "morning" could mean local or UTC hours. Either reading would change
  the gold set.

## How scoring treats these

Results are compared as full document-ID sets. A model that answers a different but equivalent
query still gets full marks, for example `label: attack` vs `attack_type: Bot` on seed-001.
Structure match is a separate, stricter metric: it compares the normalized queries.
