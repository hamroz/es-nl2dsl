# Seed set review (`seed.jsonl`)

Please read these 10 question/gold pairs before the first real benchmark run (spec §5.6:
every pair is reviewed by Hamroz before it is used).

- **Index:** `cic-ids2017`, the real Friday 7 July 2017 data: 191,033 flows,
  stamped 11:59 to 15:59 UTC (minute resolution).
  Labels are only `BENIGN` (189,067) and `Bot` (1,966).
- **Hits:** the counts below come from `es-nl2dsl bench check benchmark/questions/seed.jsonl`,
  run as the reader user on 3 Dec 2026 (re-run after the round-1 review changed seed-006 and seed-009). All 10 items passed: each gold query passes
  `validate_query` and matches 1 to 10,000 documents.
- **Split:** every item is `dev`.

| id | question | gold, in plain English | hits | notes and assumptions |
|---|---|---|---:|---|
| seed-001 | Show me every flow labelled as an attack. | `label` is `attack` | 1,966 | Same set as `attack_type` = `Bot`, the only attack in this data. Either answer scores full marks on results. Only the `label` form gets the structure match. |
| seed-002 | Show all traffic from 192.168.10.8 to 205.174.165.73. | `src_ip` 192.168.10.8 and `dst_ip` 205.174.165.73 | 271 | One direction only (initiator → responder). Every one of these flows is labelled Bot. 205.174.165.73 is the Bot C&C address. |
| seed-003 | Which connections went to port 8080? | `dst_port` 8080 | 1,261 | Destination port only. `src_port` 8080 has a further 705 flows (C&C replies started from 205.174.165.73), which are not part of the gold. |
| seed-004 | Find UDP flows where the initiating host sent more than 5,000 bytes. | `protocol` udp and `bytes_out` > 5000 | 55 | `bytes_out` is the bytes sent by the initiator. Strictly greater than. Mostly NetBIOS (137, 138), mDNS and SSDP. |
| seed-005 | Show DNS traffic (port 53) from the 192.168.10.0/24 network between 13:00 and 13:10 UTC on 7 July 2017. | `src_ip` in 192.168.10.0/24 (CIDR term), `dst_port` 53, time 13:00:00Z to 13:10:00Z inclusive | 7,795 | The window is needed: the whole day has 90,277 such flows, over the 10,000 limit. Timestamps are per minute, so the inclusive end takes in flows stamped 13:10. "DNS" means port 53 only. 2 of the day's DNS flows are TCP, so adding `protocol: udp` could change the set slightly. |
| seed-006 | Show connections to SSH servers (port 22). | `dst_port` 22 | 1,004 | Worded toward the gold: "to SSH servers (port 22)" points at the destination port. Plain "SSH traffic" would be ambiguous, because `src_port` 22 has a further 465 flows (server-side replies recorded as separate flows). Those are not part of the gold. A model that ORs both ports gets partial credit. |
| seed-007 | Show web traffic (HTTP or HTTPS) between 12:00 and 13:00 UTC on 7 July 2017 where the flow lasted longer than one minute. | `dst_port` 80 or 443, `flow_duration_us` > 60,000,000, time 12:00:00Z to 13:00:00Z inclusive | 4,919 | `flow_duration_us` is in microseconds, so 1 minute = 60,000,000. The window is needed: over the whole day this matches 16,126 flows. CIC caps flows at about 120 s, so "longer than N seconds" without a window stays above 10,000 until N is about 115 s. |
| seed-008 | Show bot activity coming from 192.168.10.15. | `attack_type` Bot and `src_ip` 192.168.10.15 | 371 | "coming from" = source. 192.168.10.15 is the busiest infected host. As destination it appears in 209 further Bot flows, which are not part of the gold. |
| seed-009 | Show traffic from 192.168.10.25 that isn't web traffic (not port 80 or 443). | `src_ip` 192.168.10.25, excluding (`must_not`) `dst_port` 80 or 443 | 2,155 | **Replaces the legacy flag scenario.** "SYN but no ACK" matches 0 flows here, because every SYN-flagged flow has ACK = 1. The first replacement, "SYN but no FIN", had a FIN clause that removed nothing. This negation does remove documents: without the exclusion, 192.168.10.25 sent 6,847 flows; with it, 2,155 (the rest is 3,543 to 443 and 1,149 to 80). "From" = source. Internal hosts as destinations receive almost no web traffic (192.168.10.5: 4,828 with and without the exclusion), so a "to host" version would test nothing. The same 2,155 flows result if `src_port` 80/443 or port 8080 are also excluded. |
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
The abstain item feeds abstain precision (correct abstentions / all abstentions) and abstain
recall (abstain items abstained on / abstain items).
