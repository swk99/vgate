# Repeated sensitive decisions under delayed event delivery

Run from the repository root with Python 3.12 (standard library only).

```sh
python -m unittest -v test_continuous
python continuous.py
git diff --exit-code -- continuous.csv continuous_dense.csv
```

Per-seed results for the [main](continuous.csv) and
[dense](continuous_dense.csv) workloads come from [continuous.py](continuous.py).
This local discrete-event simulation leaves the HTTP implementation unchanged.
It models a single ordered log, instantaneous acknowledgments and no message loss.
There is no network, Redis, concurrent mutation, admission or failover in this experiment.
Lengths are known out of band. A 752-event gap exercises the algorithm only.
It cannot fit the paper's one-byte length field.

## Design

Seeds 0 through 9 each generate 100 sessions, replayed identically at each lag.
Each session schedules 3–12 sensitive operations. Before each S, sample a length
uniformly from 0, 2, 8, 32, 64 and 256, then draw N/R/A independently with
probabilities .96/.03/.01. With probability .8 append RA before the final S.
Stop at the first blocked S. This synthetic mix deliberately exercises long gaps
and repeated decisions. It estimates neither traffic prevalence nor detection quality.

Immediately before event i (zero based), the delivered prefix has length
max(0, i − lag). Lag is in events, not seconds. The score oracle processes
all events once using gate.step. Receivers use the compiled DFA.

* Decision only sends a one-byte index of the seven-bit predicate. The checker
  advances exclusively through log delivery. The edge scans the full outstanding
  suffix backwards, including any previous S still missing from the log.
* Packed raw sends two bits per outstanding symbol rounded up to whole bytes
  per message. An empty gap has no payload. The receiver applies the gap and S.
* Transformation sends a two-byte index into the 23,205 functions on DFA states.
  The edge folds the fresh gap forward from the identity. The receiver applies
  the function, then S. Raw and transformation both advance their checkpoint
  after each S and skip subsequently delivered records already covered.

Each approach gets a different outstanding suffix when checkpoints diverge.
Counts include payload only, excluding framing, log delivery, acknowledgments,
table construction and storage. Scans count symbols examined to build messages.
They cannot establish elapsed time or CPU cost. Both summaries use fixed-width
payloads even for empty gaps. A protocol could omit them when length is zero.

## Results

Each lag has 7,470 decisions including 805 blocks. All three verdicts matched
the full-history oracle on every decision. Raw and transformation DFA states
matched after every S. The six conditions reuse sessions, so the 44,820
decisions are paired observations.

| Lag | Raw bytes | Decision bytes | Function bytes | Decision scans | Fresh scans (each alternative) |
|---:|---:|---:|---:|---:|---:|
| 0 | 0 | 7470 | 14940 | 0 | 0 |
| 2 | 6404 | 7470 | 14940 | 14655 | 12808 |
| 8 | 11429 | 7470 | 14940 | 56992 | 43200 |
| 64 | 54179 | 7470 | 14940 | 408504 | 213664 |
| 256 | 116271 | 7470 | 14940 | 1276437 | 461784 |
| 752 | 116427 | 7470 | 14940 | 2103994 | 462096 |

At lag 752, the decision payload saves one byte per verdict over the function,
but its reverse fold examines 4.55 times as many symbols. This tradeoff depends
on the chosen algorithm and checkpoint policy. In the CSV, repeated_scans is
the excess over fresh_scans, max_gap is the longest decision-only suffix,
errors counts decisions with any verdict discrepancy and state_errors counts
raw versus transformation state discrepancies.

## Limits of the main workload

Two extra columns show what the main workload does not test. `blind_errors`
counts wrong verdicts of a negative control that ignores the delivered prefix
and decides from a fresh session state. `empty_prefix` counts decisions made
before any record of the session was delivered.

1. **Zero errors do not test prefix handling at long lags.** The control makes
   5 errors at lag 2 and none at lag 8 or more. Almost every block comes from
   the forced RA just before S, which lies inside the gap.
2. **Long lags do not show partial visibility.** The prefix is empty in 3,625
   of 7,470 decisions at lag 256 and in 6,920 at lag 752. The edge then holds
   the whole session and could track its state without a summary.

The dense workload addresses the first point. Each S follows a gap drawn
uniformly from 0, 2, 4, 8 and 16 with N/R/A probabilities .50/.35/.15, and no
RA is forced. Seeds and session counts are as above. Each lag has 4,341
decisions including 693 blocks, and all three receivers matched the oracle on
every one.

| Lag | Control errors | Empty prefix | Raw bytes | Decision bytes | Function bytes | Decision scans | Fresh scans |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 0 | 693 | 202 | 0 | 4341 | 8682 | 0 | 0 |
| 2 | 518 | 418 | 3422 | 4341 | 8682 | 8233 | 6844 |
| 4 | 248 | 716 | 3422 | 4341 | 8682 | 16006 | 12044 |
| 8 | 69 | 1244 | 5110 | 4341 | 8682 | 29952 | 18796 |
| 16 | 7 | 2060 | 6816 | 4341 | 8682 | 52236 | 25620 |
| 64 | 0 | 4219 | 6816 | 4341 | 8682 | 93400 | 25620 |

The prefix matters up to lag 16 here. At lag 64 almost no prefix has arrived,
so that row has the second limit as well. The exhaustive test over all 55 × 67
state/predicate pairs below remains the evidence for prefix handling in general.

## Exhaustive checks

The reverse orbit starts with the empty-gap predicate. Track whole sets of
predicate IDs until a set repeats. The union counts all gap lengths.

| Gap alphabet | Classes at length 8 | Union | First cycle length index | Period |
|---|---:|---:|---:|---:|
| NRAS | 67 | 67 | 8 | 1 |
| NRA | 23 | 53 | 17 | 2 |
| RA | 7 | 16 | 5 | 2 |

NRA excludes earlier sensitive operations. RA also excludes ordinary events.
These are language restrictions, not measured trace frequencies.
For streaming, enumerate reachable transformations by appending symbols.
Label each by its vector of final S verdicts over all starting states.
Refine the partition by successor labels until stable. The resulting Moore
machine has 20,970 states. Both this and the full transformation require 15
fixed-width bits. The simulation transmits the full transformation.

Tests check representative prefixes and gaps for all 55 × 67 unblocked
state/predicate pairs against score replay and all 23,205 functions on all
56 starting states against DFA replay.

## Existing protocol evidence

Summing requests by the original expected column in [security.csv](evidence/security.csv)
gives 245,800 hold, 15,000 accept, 2,000 safe and 3,800 limit (266,600 total).
These are expected categories, not measured admissions. The 5,200 requests
absent from the draft Table 9 row list are lost/corrupt log or state cases
(2,000 hold, 1,600 accept, 1,600 safe). For new requests during Redis
outage the CSV groups 1,800 hold, 400 accept and 400 safe. Preserve the
safe category when regrouping. This audit did not rerun the protocol tests.
