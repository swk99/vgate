# When does length modulo m help?

This analysis assumes a deterministic one-way, zero-error encoder reset at
each boundary. It sees only the present gap. Both parties know the residue
from accepted event positions. The decoder knows its boundary state.
A deployment must justify why the encoder lacks the prefix, e.g. a new worker
receiving a segment only. A sticky worker with full history can keep the DFA
locally. Feedback allowing the checker to send its state changes the problem.

## Matched controls

Every gap below belongs to {N,R,A}*. Every update includes the same final S.
The absorbing state contributes a constant coordinate when included.

| Task | All 56 inputs | 8 live boundary inputs |
|---|---:|---:|
| Current verdict | 53 (6 bits) | 9 (4 bits) |
| Exact post-S state | 818 (10 bits) | 135 (8 bits) |

The unrestricted 67 verdicts and 23,205 pre-S transformations answer
different questions. Neither is a matched baseline for 135.
The distinct-row argument is standard [one-way communication complexity](https://arxiv.org/pdf/1604.05663).
Tracking simultaneous images is closely related to [Sin'ya, Matsuzaki and Sassa](https://arxiv.org/abs/1405.0562).
See PARITY.md for the distinguishability condition needed to transfer exact
state results to recurring verdicts. No priority claim is made here.

## General finite search theorem

Consider any finite deterministic output machine on a nonempty alphabet
whose outputs are required message classes (e.g. distinct post-S vectors).
Let R_d be all machine states reachable at length d, C_d their output set.
Iterate R from the initial singleton by taking all symbol successors.
The first repeated set gives a transient length u and a period p > 0.
The sequence of C sets inherits this period from index u onwards.
Computing the orbit can take exponential space in the machine size.

For m >= 1 put h = gcd(m,p). Define

    A_r = union of C_i over 0 <= i < u with i = r mod m
    T_j = union of C_i over u <= i < u+p with i = j mod h
    K(m) = max over 0 <= r < m of |A_r union T_(r mod h)|.

Then the optimal payload is ceil(log2 K(m)). A periodic representative i
occurs at lengths i+kp for k >= 0. These meet residue r modulo m exactly
when h divides r-i, by the linear congruence criterion. Each residue thus
has precisely the displayed union. Within it distinct required outputs
need distinct indices and across residues indices can be reused. The code
only materializes nonempty prefix buckets and h tail buckets.

**Global optimum.** Let M be the smallest positive multiple of p at least u.
Then K(M) <= K(m) for every m. At M each bucket contains at most one
transient length and only one tail phase. A bucket with transient i is a
subset of the bucket i mod m at any other modulus, since every length in
its tail phase occurs infinitely often in that bucket. For a tail-only
bucket, choose any representative of its phase and use its residue mod m.
Taking maxima proves the claim. Consequently searching 1 through M suffices
to find the smallest modulus attaining the best bit width. No monotonicity
in the integer m is assumed. With no transient, cost depends only on gcd.

**Criterion.** If b = ceil(log2 K(1)) > 0, some modulus saves a bit iff
K(M) <= 2^(b-1). If b = 0 no savings are possible. Exact length has cost
max_d |C_d| in classes and can strictly outperform every finite modulus.
A unary machine emitting a once at length zero and b forever afterwards
needs zero bits with exact length and one bit with every finite modulus.

A transmitted residue costs additional bits. Even a joint code without
prior shared context must distinguish all K(1) outputs. The seven-bit
case is illustrative. It saves no byte under independent byte alignment.

## Fixed weights, varying threshold

Run python -m waf.modulus and python -m unittest test_waf_modulus at repo root.
The table counts post-S vectors on the reachable live boundaries recomputed
at each threshold. Best m below minimizes bit width, breaking ties by m.
The best count column minimizes cardinality separately.

| Threshold | u | p | No context | Parity | Exact length | Best count | Best m |
|---:|---:|---:|---:|---:|---:|---:|---:|
| 6 |16|2|31|29|28|29|1|
| 7 |18|2|52|45|44|45|1|
| 8 |20|2|86|69|68|69|1|
| 9 |22|2|135|101|100|101|2|
|10 |24|2|201|143|142|143|1|
|11 |27|2|336|230|228|229|2|
|12 |29|2|548|367|365|366|2|
|13 |32|2|972|635|630|633|1|

At threshold 9, every odd modulus has one combined tail bucket component.
Parity attains the optimum width. Test coverage includes 200 seeded finite
machines compared with direct product reachability. This is neither a random
weight sweep nor cloud evidence. For deployment comparisons include local
tracking, packed gaps and a fused Redis read. Report feedback and context costs.
