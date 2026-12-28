# Decision consistency under partial session visibility in distributed web application firewalls

## Claim and proof

Let F_x be the integer max-plus update in gate.step and let p select the last coordinate. Fix a trusted initial vector and an ordered string with known holes. Each hole can independently take any symbol in {N,R,A,S}. Let V_t denote all reachable vectors after t positions. The reference blocks exactly when p(v) ≥ 9. The peak coordinate is sticky, so this also captures any earlier crossing. This is a guarantee about the reference policy only.

For each position with allowed set C, propagate upper vector h by the coordinatewise maximum of F_x(h) over C. Propagate lower vector l by the corresponding minimum. Both start at the trusted vector. Monotonicity gives l ≤ v ≤ h for every reachable v by induction.

**Exact extrema for this model.** Each output is a maximum of input coordinates plus fixed weights, so F_x preserves finite coordinatewise maxima. Consequently h equals the join of V_t by induction, even if no single path attains the entire vector. Its peak is attainable. At every hole F_N(v) ≤ F_x(v) for every x by inspection of the weights. Choosing N for every hole thus attains l. Known positions preserve this property by monotonicity. Hence BLOCK when p(l) ≥ 9 and ALLOW when p(h) < 9 are sound. Otherwise completions with both decisions exist. Without additional information no binary answer is always correct.

With other weights a common minimal symbol may disappear. The basic lower bound stays conservative. The optional tight=True implementation retains minimal reachable vectors after each step. Every discarded vector dominates a retained one, and applying the same suffix preserves dominance. The minimum peak is therefore exact. Frontier size can grow exponentially. The basic recurrence takes O(T |alphabet| E) time and O(states) working space for fixed alphabet and E finite transitions. Sequential resolution recomputes bounds and can take quadratic time in gap length. It reads at most d records for d holes, terminating with the reference answer when reads succeed. There is no optimality claim for newest-first.

## Measurements

Python 3.12.16, local CPU, one seed 42. All 3,906 masks of lengths zero through five were checked against exhaustive completions for both implementations. Both read orders were checked on 1,024 five-symbol strings. See tests.log. Timings in results.json cover the basic decision on the suffix only, excluding prefix computation, network, storage, and retries.

The generator first selects one of two scenarios and draws overlapping route sequences, each ending in S. It hides the last d records before S, capped at the available prefix. Each row uses the same 4,000 sessions. Stale skips the missing records. Reads count individual in-memory symbols, not RPCs or bytes.

| Maximum d | Stale disagrees | Stale allows a reference block | Initial HOLD | Read all | Newest first | Oldest first |
|---:|---:|---:|---:|---:|---:|---:|
|0|0|0|0|0|0|0|
|1|1210|1096|2129|4000|2129|2129|
|2|1397|1237|3784|8000|5361|5913|
|4|1710|1530|3991|15829|10779|13674|

Both resolution orders had zero disagreements with full history. At d=2, newest-first saved 32.99% of record reads. Initial HOLD was 94.6%, so serial remote calls might be slower than a single batch. Always denying HOLD would block all 2,000 benign scenarios at d=2. The full policy flagged 1,484/2,000 positive and 459/2,000 negative scenarios. Counting R and A with threshold four flagged 1,581 and 635 respectively. No matched false-positive comparison or generalisation claim follows. The generator explicitly favors the same stages the policy recognizes. There is no independent evidence of malicious intent.

The separate EBA smoke test used 387 edges and 79 keys in one community. Partition loads were 120, 122 and 145. All final vectors matched sequential processing. This checks key partitioning only. It measures neither web threat detection nor large-scale throughput.

## Experiments needed for Computers & Security

1. Obtain authorised, de-identified session traces from a sandbox application with independent application-side outcomes. Split by principal and time before tuning. Measure first denial before a protected side effect and benign session denial with clustered confidence intervals. Keep replay infrastructure outcomes separate from application labels.
2. Compare request-level OWASP CRS, sequence counts, CUSUM, forward likelihood and full-history Viterbi at matched benign denial rates. Keep the reference policy fixed when comparing synchronisation strategies. Review [HMMPayl](https://www.sciencedirect.com/science/article/abs/pii/S0167404811000022), partial-observation monitoring and weighted automata before claiming novelty.
3. On an isolated cluster compare single-batch reads, lazy reads in both orders and local stale decisions across measured lag distributions. Record end-to-end p99 including HOLD time, RPC count, bytes, timeouts and decision disagreement. Test unknown positions separately as out-of-model failures. Report negative results if fewer reads increase latency.
