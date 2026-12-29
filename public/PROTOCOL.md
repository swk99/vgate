# Public session data: protocol

Fixed on 2026-12-29, before any decision was computed on public data. Later changes are listed at the end.

## Question
Do the results on synthetic sessions carry over to the order, length and timing of recorded sessions? The data have no attack labels, so nothing here measures detection.

## Datasets and mapping
| Dataset | R | A | S | N |
|---|---|---|---|---|
| OTTO (Kaggle, 2022) | clicks | carts | orders | none |
| RetailRocket (Kaggle) | view | addtocart | transaction | none |

R is a product view, the same meaning as in the paper. S is the order: the irreversible request a checker would have to authorise. A is **not** an identity change. It is the state-changing step that prepares S. So the shops test a policy of the same three-stage form on real sequences, not the abuse the paper describes. View, cart, order is also the normal way to buy, so many blocks are expected and must not be read as false alarms of a tuned WAF.

## Rules
- Events keep their recorded order. Equal timestamps keep file order.
- Consecutive events of the same type with the same timestamp (RetailRocket: the same transaction) are one request.
- Two session definitions: `published` (as in the dataset; RetailRocket: one per visitor) and `idle30` (a new session after 30 minutes without an event).
- A decision is needed at each S. `live` counts the S up to and including the first blocked one in a session, since a block is permanent. `all` counts every S. `live` is the main result.
- Gaps: (1) the last d = 1, 2, 4, 8, 16, 32, 64 events before S, for S with at least d earlier events; (2) all events of the last 1, 5, 30, 60, 300 seconds before S, as if the log arrived that late. Both are injected. The datasets do not record log delay.
- Weights and threshold are those of gate.py. Nothing is tuned to the data.

## Reported whatever the outcome
Blocked sessions and decisions; decisions that change when the gap is ignored, in both directions; undecided share without a hint and with the one-bit hint; summary against full history; raw gap size; summary classes seen and their entropy; gap contents.

## Changes
None.
