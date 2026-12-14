# Design D on Kaspa testnet-10 (EXPERIMENTAL)

The node evidence for every transaction is in `results/testnet-log.jsonl`, the
raw log. `results/testnet-summary.md` is generated from that log and lists
every txid, mass, fee and node verdict. This document states what the
evidence shows and what it does not.

## Network (observed via the public resolver, official wRPC client 2.1.0)

- **Nodes.** `testnet-10`, server version 2.1.0, synced, UTXO index on. Several
  resolver nodes served the run (`*.kaspa.stream`, `*.kaspa.green`,
  `*.kaspa.red`). At the start the virtual DAA score was 648,760,476.
- **Covenants are active.** Rusty-kaspa 2.1.0 has no Toccata fork switch: v1
  transactions and covenants are unconditional. The node accepted v1
  genesis and continuation outputs, and its UTXO index returns `covenant_id`.
- **Transaction version.** A covenant output in a v0 transaction is rejected
  in isolation ("transaction output #0 has covenant field but transaction
  version is 0").
- **Parameters.** `TESTNET_PARAMS` (testnet-10) has the same mass parameters
  as `MAINNET_PARAMS` (`dnet info`):
  - block mass limits: compute 500,000, transient 1,000,000, storage 500,000;
  - same per-byte masses;
  - max signature script 250,000 B.
- **Fees.** The node's fee estimate was 100 sompi/gram, which is the
  100,000 sompi/kg minimum relay fee the measurements assume. Every fee the
  harness computed locally was accepted.
- **Masses match the node.** Each accepted transaction's mass matches the
  local `MassReport`, and the node enforced the transient limit at exactly
  1,000,000 (see the 8-deposit sweep).
- **Chained covenant transactions.** S-B was submitted while S-A was still
  unconfirmed. It was accepted and confirmed in all 6 lineages.

## Sequence executed (all accepted and confirmed; txids in the summary)

| Step | Result |
|---|---|
| A0 funded; S-A genesis; S-B bind (chained) | Lineage 1: C = `43a8b5c1…`. Lineage 2: C = `2df1bac7…`. |
| First safe address verified | The S-B output is accepted carrying C, with lineage C in its script, before any deposit was sent there. |
| Bound vault funded (5 KAS at A2), then swept by a rotation | Accepted, 2 inputs. |
| Rotation, payment (3 KAS) | Accepted. The payment output carries no covenant (checked on the node). |
| Late deposit at spent A2, swept by the live vault | Accepted. The deposit was recovered and the successor carries C. |
| Four deposits at A2–A5 (four generations), one sweep | Accepted, 5 inputs. |
| Seven deposits, one sweep (maximum) | Accepted on lineage 2: 246,692 B, transient 986,768, fee 0.50000 KAS (minimum 0.49338). |
| Eighth deposit, next sweep | Accepted. |
| Lineage check | After every spend, the node's UTXO index shows the successor (output 0) carrying C. No other output of these transactions carries a covenant. |

**Costs** (minimum relay fee + 10 %, capped at MAX_FEE):

- bootstrap S-A + S-B: 0.19962 KAS;
- rotation: 0.09981 KAS;
- payment: 0.09992 KAS;
- 1-deposit sweep: 0.16308 KAS;
- 4-deposit sweep: 0.35290 KAS;
- 7-deposit sweep: 0.50000 KAS.

## Adversarial results

| Test | Node verdict (category) | Local attribution |
|---|---|---|
| Genesis claiming a wrong covenant id | consensus covenant: WrongGenesisCovenantId | same |
| Continuation with a wrong covenant id | consensus covenant: WrongGenesisCovenantId | same |
| Authorizing input out of range | consensus covenant: AuthInputOutOfBounds | same |
| Covenant output in a v0 transaction | consensus, in isolation | — |
| 8-deposit sweep | mass: transient 1,101,812 > 1,000,000 | — |
| Fork: two outputs continue C (owner-signed, sacrificial lineage) | script rejected | X3 |
| Genesis covenant on the payment output (owner-signed) | script rejected | X5 |
| Successor to a foreign root (owner-signed) | script rejected | X6 |
| Fee above MAX_FEE (owner-signed) | script rejected | fee cap |
| Bootstrap without genesis (owner-signed, and attacker variant) | script rejected | S-A `started != none` |
| S-B binding a foreign or zero lineage | script rejected | X6 |
| Deposit spent without the live vault (twice) | script rejected | W1 |
| Live vault at input index 1 | script rejected | X1 / W1 |
| Continuation moved to output 1 | script rejected | X3 |
| Earlier generation's witness replayed | script rejected | `nextRoot != root` |
| Payment amount or script altered after signing | script rejected | Lamport |
| Successor redirected after signing | script rejected | X6 |
| Deposit at unbound A1 in a sweep | script rejected | W2 on the deposit (input 0 is also stale) |
| Double spend of a swept deposit | UTXO: missing input (orphan disallowed) | — |
| Replay of a confirmed sweep; rebroadcast of a confirmed payment | UTXO: "already accepted by the consensus" | — |
| Conflicting sweep of the same live UTXO | UTXO: the genuine sweep had already been accepted, so the rival's input was missing | — |

**No adversarial transaction was accepted.**

What the node's script errors do and do not show:

- A script error says only "script ran, but verification failed". It does not
  say which `require` failed, so rule attribution comes from the local engine
  run on the same transaction.
- Some attacker variants keep a genuine witness on a changed transaction. For
  those, the Lamport check would also fail. The owner-signed cases carry a
  valid signature over their own digest, so only the named rule can reject
  them.

## Defects found and fixed during the run

1. **The fee was not capped before signing.**
   - What happened: for the 7-deposit sweep on lineage 1, minimum + 10 % came
     to 0.5427 KAS, above MAX_FEE. The check ran only after signing, and an
     attack variant then published the witness.
   - Consequence: generation 8 of lineage 1 is committed to an unbroadcastable
     digest. The signing log correctly refuses a second digest, so lineage 1
     ends at g8. Stranded: 36.76 KAS in the live vault plus 9 deposits
     (testnet only).
   - Fix (wallet only, `tn_wallet.capped_fee`): the fee is decided before
     signing and capped at MAX_FEE. A shape whose minimum fee exceeds the cap
     is refused before signing: the 8-deposit shape was refused this way on
     lineage 2. Attack variants go out only after the genuine transaction has
     passed its pre-broadcast check.
   - Regression tests: `test_tn_wallet.py`.
2. **Harness budget for negative tests.**
   - What happened: a failing input committed a zero compute budget, so the
     node stopped at "script units exceeded" before reaching the rule.
   - Fix: failing inputs now commit a 2,000,000-unit budget
     (`FAILING_INPUT_UNITS` in `net/src/main.rs`). Every affected test was
     repeated on lineage 2.
   - The earlier budget-limited rejections remain in the log and are labelled
     as such.
3. **Harness bugs.** A crash on version-0 masses, and a bytes-in-JSON state
   write (which cost one duplicate 0.5 KAS deposit). Both fixed.

No contract defect was found, and the contract is unchanged:
`d-lineage-vault.json` sha256 `98647e8c…ba513d`, the same as the debugger
suites.

## Not established

- **Relay to other nodes is not directly observed.** Transactions were
  accepted by the submitting node and later seen confirmed by resolver nodes
  that were sometimes different, but no mempool was sampled on a second node.
- **Covenant merging and a genuine conflicting-sweep race** were tested
  on-chain later: see `ADVERSARIAL-TESTS.md`.
- **A26 is local only.** The signing log's refusal of a second digest is a
  wallet property (tested locally and in `keyreuse`). The network cannot
  observe it.
- **Confirmation depth is small.** "Confirmed" means the node's UTXO index
  reports the output in an accepted block, with tens to thousands of DAA
  confirmations when checked. No finality or pruning-depth wait was made.
- **The key derivation is the v5 wallet's** (HMAC over a random seed in
  `state/seed.hex`). Witnesses reveal only the signing generation's selected
  secrets.

## Reproduce

```
cd lamport-test/measure && cargo build --release
cd ../design-d/net && cargo build --release
cd ../testnet
python -I -B test_tn_wallet.py
python -I -B run_testnet.py
python -I -B summarize.py
```

`run_testnet.py` resumes from `state/chain.json`. A fresh run needs an empty
`state/` folder, with the funder address (`../net/target/release/dnet funder
state/funder.key`) funded from the testnet faucet.
