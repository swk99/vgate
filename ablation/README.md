# VGate 1-bit ablation

Run `python compare.py` (Python 3.12, standard library) from the repository root. It overwrites results.csv. gate.py and bench.py are from the original VGate PoC. No theory.py is required. Seed 42 is the replication run. Seeds 0–9 repeat the same generator with new draws. The console prints maximum gap, mode, seed 42 reads, then mean, minimum and maximum reads across 0–9.

Each run has 4,000 synthetic sessions ending in S. Hide up to d immediately preceding symbols, keeping the prefix state and actual gap length known. Generate the hint from the true gap. Count the smallest number of newest-first reveals that make the reference decision unanimous over all compatible words. Enumerate all four symbols including S even though the synthetic gap generator never draws S. Using a narrower alphabet would change the information model. Costs exclude hint production, metadata, transport, and ordering. Enumeration is exponential and for validation only.

- none ignores side information.
- no_A_only uses a verified absence certificate. All other cases remain unrestricted.
- contains_A uses both outcomes of an exact presence flag. A positive answer constrains the entire gap jointly.
- last_A reports whether the newest missing event is A.
- gap_S reports whether replaying the gap from START followed by a hypothetical S reaches the blocking threshold. The producer has the gap and policy but no prefix. The checker uses both bit values.

Initial counts sum to 4,000. Errors are against the complete reference decision. full_reads counts missing symbols. A d=4 gap may be shorter than four. No claim about intrusion detection, optimal hints or wall time. The 440,000 decisions reuse sessions across methods and gap lengths.

## Next comparison
Use a 6-bit state ID with ordering/version overhead and a packed 2d-bit raw gap. For d=2 even raw symbols fit in four bits. If the producer knows the prefix and operation, it could also send the decision itself. Measure hint creation and transfer on the critical path before claiming any advantage. Never infer absence from silence. Bind a hint to the exact session, interval, snapshot and policy version.

## Related reading
- https://arxiv.org/abs/2004.04214 (loss relation and symbol counts, sections 3–4)
- https://arxiv.org/abs/1907.07761 (abstract event streams)
- https://arxiv.org/abs/1102.2521 (residual obligations)
- https://doi.org/10.1145/3019612.3019827 (loss-tolerant LTL, abstract only)
- https://www.sciencedirect.com/science/article/pii/S0022000020301021 (selective monitoring)
