# Design D timing: instantiation and rotation (testnet-10)

## Where the numbers come from

- **Measured on:** 2026-12-14 on this Windows machine, against `testnet-10`
  (node 2.1.0, mostly `vector-10.kaspa.green`, reached through the public
  resolver). Script: `timing_test.py`. Raw data: `results/timing.jsonl`.
- **Accounts:** two fresh lineages, accounts 401 and 402, each instantiated
  and rotated three times. Every key signed once, through the normal
  signing log.
- **Why the earlier results were not reused:** the earlier testnet log only
  has one-second timestamps, taken around 3-second polling and other steps.
  It cannot separate construction, signing or validation, so the operations
  were repeated with instrumentation.

### How each phase is measured

1. **Construction:** builds the shape, runs the fee probe (one local engine
   dry run) and builds the final transaction.
2. **Lamport signing:** the signing-log write (fsync), then Lamport signing,
   then verification.
3. **Local validation:** the full engine dry run of the signed transaction.
   Most of this is process start-up; the engine itself is reported
   separately.
4. **Broadcast to mempool:** opening a resolver connection plus the submit
   RPC, until the node answers "accepted". Both parts are reported.
5. **Broadcast to block:** from the node's answer until the output appears
   in the node's UTXO index, which means it was accepted in a block.
   - Polling is every 0.5 s, but every poll opens a new resolver connection
     (about 1 s).
   - So this time is an **upper bound with about 1 s resolution**.
6. **Total:** from the start of construction until the output is in a block.

## Rotation (6 samples)

| Phase | Typical | Range |
|---|---|---|
| 1. Construction | 0.024 s | 0.022–0.026 s |
| 2. Lamport signing | 0.002 s | 0.002 s |
| 3. Local validation | 0.03 s (engine alone: 6 ms) | 0.028–0.032 s |
| 4. Broadcast to mempool | 1.1–1.4 s, of which the submit RPC takes 0.28–0.32 s and the rest is connecting | outlier: 21.1 s (one 20.8 s connect) |
| 5. Broadcast to block | 1.1–1.7 s, the upper bound | outliers: 20.7–21.1 s (a slow resolver connect while polling) |
| 6. **Total, start to in block** | **2.6–2.8 s** | outliers: 21.9–24.6 s |

Without the connection outliers, a rotation takes **about 2.7 s** from
start to confirmation. The node's own work, the submit RPC answer, takes
**about 0.3 s**.

The local work is negligible: construction, signing and validation
together take under 0.06 s.

## Instantiation: S-A genesis, then S-B binding chained on it (2 samples)

S-B is submitted straight after S-A is accepted into the mempool, so there
is only one wait for a block: S-B's.

| Phase | S-A | S-B |
|---|---|---|
| 1. Construction | 0.054–0.058 s | 0.030–0.031 s |
| 2. Lamport signing | 0.002 s | 0.002 s |
| 3. Local validation | 0.03–0.07 s | 0.03 s |
| 4. Broadcast to mempool | 1.3–1.7 s (submit RPC 0.29–0.31 s) | 40.8–40.9 s in both samples (connect 40.4–40.6 s; submit RPC 0.28–0.34 s) |
| 5. S-B broadcast to block | — | 1.26 s and 21.0 s (one slow polling connect) |

**Totals:**

- start of S-A to S-B in block: **44.0 s and 63.4 s**, as measured;
- funding A0 beforehand (funder payment until in block): 3.2 s and 21.6 s.

Both S-B samples hit a resolver connect of about 40 s. That is the harness
opening a new wRPC connection per command through the public resolver; it
is not the vault. Taking out the connection time, an instantiation costs:

- two local passes: under 0.2 s;
- two submit RPCs: about 0.3 s each;
- one block wait: about 1.3 s.

That is **about 3–4 s end to end**. The 44–63 s actually measured is what
this harness currently gets through the public resolver.

## Limitations

- **Every harness command reconnects.** `dnet` opens a new resolver
  connection for each command. Connections sometimes take 20 s or 40 s
  (they look like timeout steps), and those outliers dominate the totals.
  A wallet that keeps one connection open would not pay this cost; that
  was not measured here.
- **Block times are upper bounds.** "In block" means the node's UTXO index
  shows the output, polled with about 1 s resolution. Deeper confirmation
  (finality) was not measured.
- **Few samples.** There are 2 instantiations and 6 rotations, on public
  nodes, from a single machine.

## Reproduce

```
cd lamport-test/design-d/net && cargo build --release
cd ../testnet && python -I -B timing_test.py 403     # any unused account number
```
