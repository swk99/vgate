# Data for the paper

All input is synthetic. It contains no real users, requests or personal data.

| File | Content |
|---|---|
| [campaign.csv](campaign.csv) | Results of the final campaign on GKE, 2026-12-29. One row for each of 728 measurements |
| [settings.txt](settings.txt) | Commit, zone, machine types, CPU platform and GKE version. The project name is left out |
| [sessions.csv](sessions.csv) | The 28,000 synthetic sessions sent in the campaign |
| [../security.csv](../security.csv) | Attack and failure tests, 266,600 requests in 27 cases. Run in a local Linux container with real Redis 7.4.12, not on GKE, at commit 9a7191d |

## campaign.csv

Made by `bash deploy/gcp.sh run final`. The [schedule](../../deploy/README.md#final-campaign) and [column meanings](../../README.md#protocol-and-metrics) are documented there. `part` is one of:

- **latency:** three checkers, no added delay.
- **delay:** delay added inside the checker before each Redis call. It is not a measured network delay.
- **load:** one checker limited to one CPU. Offered rates go past its limit on purpose, so requests beyond 512 in flight were dropped: 2,683,493 of 9,048,000.

There were no errors and no wrong decisions in any part, and no drops outside the load part. In the load part `start_lag_p99_ms` reaches 36.8 ms past the limit, so use those rows for throughput and not for latency.

The raw time of every request was not stored. Each row has the median, p95 and p99 of its measurement.

## sessions.csv

Regenerate it with the same bytes from the repository root:

```sh
python sessions.py > evidence/final/sessions.csv
```

- `seed` is 41 plus the repeat number. `used_in` is `all` for the first 2,000 sessions of a seed. The rest were used only by the load part.
- `events` ends with the sensitive operation S. For a gap of d records, the missing part is the last d events before S. Shorter sessions are padded on the left with N.
- `blocked` is the reference decision with all records visible. It is the same for every d used.
- Session IDs, signing keys and the Redis password were random, are not published and do not affect decisions.
