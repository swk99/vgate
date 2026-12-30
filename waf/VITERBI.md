# Communication for ordered max-plus monitors

## Model

An event x acts on a score vector by v' = M_x (max-plus) v, with rows as
destinations. Entry (i,j) is the weight of j to i, or minus infinity.
Induction by the last edge gives the best path score ending at each i.
For g = x1 ... xd, the transfer is M_xd ... M_x1, with identity at d=0.
Include the terminal S in the product if required. This is Viterbi-style
scoring with hand weights. There is no probability model or path traceback.

The encoder sees the current segment alone, with no feedback or prior
session memory. The decoder holds an arbitrary reachable live prefix.
An absorbing peak has a zero loop and no outgoing edges to other states.
It blocks at integer threshold tau. A live prefix has peak below tau.
We preserve the verdict and, on allow, every non-peak score. The exact
old peak below tau is immaterial to future blocks. Assume serial, complete
segments and a trusted event mapping. This is policy equivalence only.

## Upper bound for any integer max-plus policy with bounded live scores

Each non-peak coordinate j, whenever finite on live reachable states,
lies in a known integer interval [a_j,b_j] of width L_j = b_j-a_j+1.
Omit permanently absent coordinates. Let L be the largest width.
Let P count ordered pairs (i,j) reachable by a path in the union support
of the matrices, including zero-length paths, excluding the peak as source.
For the peak destination use [tau,tau] and width 1.

**Theorem.** For one segment, a fixed-width message of at most

    sum over P of ceil(log2(L_i + L_j)) <= P ceil(log2(2L))

bits suffices, independently of segment length. This counts payload only.

**Proof.** For coefficient w of the product at (i,j), replace values below
a_i-b_j by minus infinity. Cap larger values at b_i-a_j. The closed interval
has L_i+L_j-1 integers, plus one absent code. For the peak row the test
w + v_j >= tau is unchanged, including absent inputs. The previous peak
cannot cause a block. For an allowed result, a discarded term lies below
the lowest possible finite output and cannot attain a finite maximum.
If the maximum is absent, no finite term with finite input exists.
A strictly capped term with finite input would exceed b_i before clipping,
contradicting the live bound. Thus each live maximum is recovered exactly.
Unreachable pairs are implicit. Induction at successive boundaries proves
recurring equivalence. Clip only the completed product; intermediate clipping
has no such proof. The result bounds transmission, not arithmetic workspace.

For the gate.py weights and positive integer tau, r is in [-3,tau+6] and a
in [-4,tau+8] when finite and live. Indeed p_t < tau implies a_(t-1) <=
tau+2, hence r_(t-2) <= tau+4. The next two r increments are at most one,
and a_t <= max(2,r_(t-1)+3,a_(t-1)+1). Initial steps satisfy these bounds
directly. Thus L <= tau+13. There are eight one-event edges but ten pairs
in the closure (including the peak loop). Removing the peak source leaves
nine, and the constant base row can also be omitted. This conservative
bound need not beat the enumerated boundary code. For one verdict alone
the peak row suffices. For n ordered coordinates, P <= n(n+1)/2 - 1.

## Why one-step sparsity alone is insufficient

**Theorem.** Even with a fixed alphabet, forward-only edges and loops,
constant live score width and O(k) one-step edges, some families require
at least k^2 bits to preserve recurring verdicts, even given exact length.

**Construction.** Arrange a constant zero base, three k-cell registers
X,W,O, a probe and a peak in that order. All except the base start absent.
Unmentioned cells keep their values by zero loops. A shift moves contents
one cell toward larger indices and fills the first cell with absence.
The following actions are max-plus linear. Overwrites omit self-loops.

* seed sets X[0] from the base. shift shifts X.
* Digit b in {0,1} shifts W, inserting X[k-1]+b at W[0].
* commit sets O[j] to max(O[j],W[j]) simultaneously.
* move shifts O. read copies O[k-1] into the probe.
* S updates the peak to max(peak,probe). Threshold is 1.

Every register score is absent, 0 or 1 under arbitrary words. The union
support has only linear size. With zero-based indices, prefix seed,
k-1-i shifts, S creates a live input with its sole finite X at k-1-i.
For any binary k by k matrix send its rows in order, each in reverse digit
order followed by commit and shift. All gaps have length k(k+2). During
row i only, X[k-1] is zero. Each row overwrites W completely. Hence after
the gap and S the session is live and O holds row i. A continuation of
k-1-j moves, read, S blocks exactly for entry (i,j) equal to one.

Two distinct matrices differ at some (i,j). Choose that same prefix and
continuation for both. A colliding message forces identical observations
and a wrong verdict. Therefore all 2^(k^2) messages are necessary. The
closure contains all k^2 X-to-O pairs. This witnesses quadratic dependence
on stage count, even for verdict-only recurring use. It does not contradict
a smaller bound for a single verdict or settle a chain restricted to
mandatory loops and adjacent forward transitions.

**More levels.** For D >= 2 use digits 0 through D-1, threshold D-1 and
test(c) copying O[k-1]+D-1-c into the probe for 1 <= c < D. Replace read
by test(c). The continuation now tests entry >= c, distinguishing all
D^(k^2) matrices. Finite values lie in [0,2D-3]. The union support is
unchanged, but the alphabet grows with D. This gives worst-case order
P log L for this model, counting distinct support pairs across symbols.

## Reproduction and prior work

Run python -m unittest -v test_waf_viterbi from the repository root.
Tests cover 1,365 words through length five including the empty word,
3,000 seeded segment/prefix pairs, all binary matrices through k=3 and
all four-level matrices at k=2. The implementation stores conceptual
coefficients rather than serialized fields. No empirical detection rate,
typical-case forgetting or publication priority is asserted.

See [HMM attack monitoring](https://arxiv.org/abs/1807.09764) and
[Maleki et al. on rank convergence](https://www.microsoft.com/en-us/research/publication/parallelizing-dynamic-programming-through-rank-convergence/).
A constant verdict over reachable inputs need not imply rank one.
In fact the full gate.py product has finite base and peak diagonal entries
and an absent base-from-peak entry, ruling out a single max-plus outer
product. Analyze restricted boundary outputs separately.
