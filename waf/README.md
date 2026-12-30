# VGate after a request WAF

The lab routes synthetic traffic through an OWASP ModSecurity CRS nginx reverse
proxy to an isolated HTTP backend. A harmless marker rule rejects a request
with 403 before the backend sees it. Each mode checks that dropping R leaves
AS allowed. The backend emits 409 for a session denial and 204 for success.
The lab models request-phase filtering only. Ignore response-phase decisions
when defining the event stream. Only sensitive operations are session-gated.

## Boundary algorithm and proof

Assume a reliable, serial stream of accepted events for one trusted session.
Use the minimized reference DFA with absorbing block state D. Start at 0,
commit immediately after every S and stop on denial. Thus the next segment
starts in B = ({0} union {delta(q,S) for q in Q}) minus {D}. Every such
state is reachable because the DFA is reachable and D is absorbing.
A gap g contains only N,R,A. Maintain the vector I(g) of delta(b,g) for
each b in B. Start from the identity vector and append symbols componentwise.
At S emit the index of F(g) = delta(I(g), S) componentwise. The checker
selects its coordinate, commits that state and denies iff it equals D.
Reset the encoder on success.

Induction on gap length proves the image invariant by DFA composition.
Induction on successive S boundaries then yields exactly the full-history
state and verdict. A WAF rejection produces no event, so cannot turn into
an allow or contribute to later scores. This assumes the proxy is the sole
ingress and correctly classifies accepted requests.

For a deterministic one-way encoder that sees only g, with no length or
other side information, reproducing the exact minimized state for every b
requires distinct messages for distinct F vectors. A differing coordinate
witnesses a decoding contradiction. Vector IDs attain this bound. Exhaustive
closure under N,R,A from identity gives 8 inputs, 1,515 reachable images and
135 distinct outputs. Since 128 < 135 <= 256, eight bits are necessary and
sufficient. This lower bound need not apply to verdicts alone, known lengths,
or an encoder that tracks the prefix. The 1,515 encoder states need 11 bits
with this construction. No streaming minimality claim is made.

## Azure student lab

Check the subscription's Allowed resource deployment regions policy and
remaining credit first. Use one existing dedicated Linux Azure VM with
Docker in an allowed region. No managed gateway, cluster or inbound lab
port is needed. From the checkout on the VM run

    bash waf/run.sh > results.csv 2> environment.log

Record VM SKU, region, commit and image digests. Reuse the CRS digest via
CRS_IMAGE for replication. Retain results only on exit 0. Containers and
the private network are removed on exit. VM billing is separate. Deallocate
the VM after copying results and check remaining storage charges.

Five shuffled method orders compare WAF only, local scoring, packed gaps
and boundary IDs. Each row covers ten sessions of (N^d S)^3 RAS. Timings
include the final two-event gap as well as three d-event gaps per session.
Each S uses a new HTTP connection. Percentiles are nearest ranks across 40
checks. Seeds vary order only. Payload bytes are modeled internal handoffs
within one Python process, excluding metadata. This is a functional pilot,
not a distributed latency benchmark. Synthetic routes supply session identity
and mode. No authentication, replay, durable state, or live application is
included. Never expose these test routes. This uses self-hosted ModSecurity,
not the Azure-managed WAF service.
