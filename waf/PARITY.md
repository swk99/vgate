# Exact recurring decisions with one bit of shared context

Run from the repository root on a single Linux VM (target Azure Poland
Central, polandcentral). This calculation needs Python only.

    python -m waf.parity
    python -m unittest -v test_waf_boundary test_waf_parity

Use the model in README.md. For every gap over N,R,A the encoder sees only
that gap. The checker retains the committed boundary state. Both know the
policy and, optionally, the same side information h(g). All pairs of input
boundary states and gaps must be supported. The encoder has no feedback about
the boundary state and retains no history across gaps. No auxiliary messages
or timing information convey the gap. Terminate on denial.

## Theorem

Let F(g) map each admissible boundary state to the state after gS, including
the absorbing denial state. Suppose any two different live boundary states
are distinguishable by some future sequence of sensitive decisions.
The minimum fixed-width deterministic zero-error payload for preserving
all recurring verdicts is

    ceil(log2 max_z |{F(g) : h(g)=z}|).

Proof. Within a side-information class, different vectors differ at a
reachable boundary input b. Use the same prefix reaching b in both runs.
If a message collides, the checker has identical observations. Either the
current verdict differs or two live successor states differ. In the latter
case append a distinguishing continuation. Its successive gaps give identical
messages in both runs until a verdict must differ, a contradiction. Conversely,
index vectors separately within each class. Decoding the current coordinate
reconstructs the successor, so induction gives the entire verdict stream.
The argument assumes past side information is not later revealed through
another channel. The eight live states here have distinct binary signatures
over the 135 next-gap tests, verified by test_sizes_and_cycle.

## Finite certificate for the reference policy

| Shared information | Largest class of distinct vectors | Worst-case bits |
|---|---:|---:|
| None | 135 | 8 |
| Gap parity | max(99,101) = 101 | 7 |
| Exact length | 100 | 7 |

The product of the image machine and parity counter visits every reachable
(image, parity) pair by closure. Each transition appends one symbol and flips
parity. The sets of image states at exact lengths first repeat at lengths
22 and 24, hence all subsequent layers repeat with period two. The maximum
100 occurs at length 19. The lower bound there applies even to a decoder
given the exact length. Thus parity attains the same worst-case bit width
as full length. A constant context fails, so two context values are minimal
for a seven-bit payload in this model. Both encodings occupy one byte when
byte aligned. Sending parity separately costs the saved bit. A shared
contiguous counter must count precisely the accepted events in this segment.

The forward compiler starts with classes by output vector and refines by
successor classes. After k rounds equality means identical outputs under
all suffixes up to length k, by induction. At stability this covers every
suffix. All classes are reachable, so the 1,401 states are minimal for
emitting the unconditional vector ID. This does not prove minimal encoder
memory for context-dependent IDs.

## Experimental scope

The existing HTTP lab uses the unconditional byte. The parity experiment
is separate and checks exact state reconstruction. For performance, compare
against local full-state tracking and packed raw gaps on the same VM.
Only use Azure SQL Database as a separate remote-state baseline if testing
database synchronization. Report its network cost separately. Neither SQL
nor an Azure deployment is required for the theorem.
