# Public session data

The synthetic workloads of the paper, checked against recorded sessions. [PROTOCOL.md](PROTOCOL.md) fixes the mapping of events to N, R, A and S and the metrics. It was written before any decision was computed on public data and lists every later change.

```sh
public/fetch.sh retailrocket flaws otto      # about 2.7 GB to download, 14 GB unpacked
python public/replay_public.py retailrocket data/rocket/events.csv
python public/replay_public.py flaws data/flaws
python public/replay_public.py otto data/otto/otto-recsys-train.jsonl data/otto/otto-recsys-test.jsonl
python public/check_public.py r data/rocket/events.csv
python -m unittest test_public
```

Only aggregate counts are kept here, in [results](results). No records are redistributed.

| Dataset | Licence | Sessions | Requests |
|---|---|---|---|
| [OTTO](https://github.com/otto-de/recsys-dataset), doi 10.34740/KAGGLE/DSV/4991874 | CC BY 4.0 | 14,571,582 | 227,720,503 |
| [RetailRocket](https://www.kaggle.com/datasets/retailrocket/ecommerce-dataset) | CC BY-NC-SA 4.0 | 1,407,580 visitors | 2,750,348 |
| [flaws.cloud CloudTrail](https://summitroute.com/blog/2020/10/09/public_dataset_of_cloudtrail_logs_from_flaws_cloud/) | none stated by the author | 9,355 addresses | 1,875,322 |

## What it shows
First S of each session, sessions as published. Lag L means that all events of the last L seconds before S are missing.

| | OTTO | RetailRocket | flaws.cloud |
|---|---|---|---|
| Sessions blocked by the policy | 29.1% | 1.4% | 25.1% |
| First S blocked | 94.0% | 82.9% | 8.8% |
| Something missing at L = 5 / 60 / 300 s | 0.01 / 19 / 72% | 0.03 / 6 / 58% | 1.4 / 3.6 / 9.3% |
| Decision changes if the gap is ignored, L = 300 s, gap not empty | 31.5% | 59.8% | 17.7% |
| No decision without a hint, same gaps | 43.2% | 67.3% | 51.0% |
| No decision with the one-bit hint | 23.7% | 28.2% | 25.2% |
| Gap length, p50 / p99 / max | 3 / 12 / 89 | 2 / 6 / 21 | 3 / 239 / 752 |
| Raw gap larger than one byte | 23.9% | 3.0% | 38.7% |
| Summary against full history | 0 mismatches | 0 mismatches | 0 mismatches |

- The policy as written is not usable as a shop policy. View, cart, order is how people buy, and long runs of views are blocked without any S.
- With shoppers, a gap exists only if the log is late by tens of seconds or more, and then it is short. Nine in ten raw gaps fit in two bytes there, so the summary has no practical size advantage. Long gaps occur in the automated traffic of flaws.cloud.
- The summary agreeing with the full history follows from the theorem. Here it only checks the code.

## Limits
- No labels, so no detection or false-positive rate. A cart event is not a change of identity.
- The shop logs hold product events only. Page loads, searches and API calls are missing, so real gaps would contain more requests than these.
- Log delay is assumed, not recorded. CloudTrail times have a resolution of one second.
- flaws.cloud is a public attack exercise with one account, not normal use, and few of its sessions have an earlier event before the first S (658 of 4,889).
