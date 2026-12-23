# Design D wallet

> Experimental — Kaspa Testnet Only — Not Audited or Production Ready.

**What you back up:** the seed, which is secret. You also record the lineage
id C, which is public. There's no log to keep forever.

## Modules

| File | Role |
|---|---|
| `vault.py` | `DesignDVault`: `bootstrap`, `spend` (rotate, pay, sweep), `rebroadcast`, `settle`, `recover`, `release` |
| `journal.py` | Rolling pending journal: the key-reuse guard |
| `finality.py` | Rule E: when an output is final enough for a key to depend on it (R7) |
| `builder.py` | Deterministic transactions and the fee decided before signing |
| `keys.py` | Lamport keys and scripts from the seed (v5 derivation) |
| `chain.py`, `dnet_cli.py` | Node access via `net/dnet` (`DnetChain(rpc_url)` for a specific node); the dry run is offline |
| `test_dwallet.py` | Regression tests (39), run by `run-all` |

## Rules

1. **Exactly one live output.** The live generation is the single UTXO
   carrying C. It must continue the journal: its outpoint is
   `(txid of the previous generation, 0)`. Anything else is refused,
   including a stale node, a node showing a fabricated output, or two
   outputs carrying C.
2. **Journal before signature.** The digest is committed and fsynced first.
   The same digest can be signed again, which reveals nothing new. A
   different digest is refused. Once signed, the transaction is kept and
   only ever **rebroadcast**.
3. **Deterministic transactions.** The same live output and the same intent
   (deposits, payment) give the same digest, in any process and in any
   deposit order. A crash between commit and broadcast therefore rebuilds
   the identical transaction.
4. **No key depends on an output that can still be undone (rule E,
   `finality.py`).**
   - **Sweeps:** `spend()` sweeps a deposit only if, on the chain node and on
     every witness (`DesignDVault(..., witnesses=[DnetChain(url), ...])`), it
     is unspent with the expected script and value, and its `blockDaaScore`
     is below the DAA score of the node's pruning point. The pruning point is
     read first, and every node must return an identical entry.
   - **Malformed or duplicate outpoints**, and outpoints already spent by
     another pending transaction, are refused before any node is asked.
   - **Settling:** `settle()` drops every generation below the live one only
     once the live output passes the same rule. A settled generation never
     signs again, whatever the digest.
   - **The wait:** about 30–42 h after acceptance, because the pruning point
     trails the 12 h finality window.
   - **Why it holds:** see the module docstring, which gives the
     kaspa-consensus 2.1.0 source lines.
5. **No silent loss.** A missing journal, a bad checksum, a torn line or a
   bad header all raise an error. `recover()` then:
   - rebuilds from the UTXO set;
   - settles the spent generations;
   - **quarantines** the live generation, recording any mempool spenders;
   - keeps a damaged journal aside and never replaces an intact one.

   Releasing the quarantine needs an empty mempool for the live output and
   the exact statement "No transaction signed by this generation exists
   outside this wallet."
6. **Schnorr only at setup.** The funder pays A0. From then on every fee
   comes from vault inputs.

## Why old keys are safe and A0/A1 keys are not

The contract scenarios `d_scenarios.py` L1–L6, run by the official engine
and the debugger, show:

- **A spent bound key (generation ≥ 2) can move nothing.** A late deposit
  at its address is refused to it (L1, L2). Only the live vault can sweep
  that deposit.
- **Keys 0 and 1 can still spend late deposits at A0/A1 (L3–L5).** That's
  why the journal refuses them, first while their bootstrap entries are
  pending and then permanently once settled.

## Not resolved by the wallet

- **A signature that left the device, plus a lost journal.** Recovery
  can't see a signed transaction that is neither on chain nor in the
  mempool. It quarantines the live generation, but releasing the quarantine
  rests on the owner's statement.
- **Trust in the node at recovery.** After recovery the wallet has nothing
  to check the node against: the live output and the mempool spenders come
  from one node. Use your own node. `api.kaspa.org` or a public resolver
  node is a third party.
- **The lineage id C must be known for recovery.** It's public, so write it
  down. Without it, an indexer can find it from A0's history.
- The earlier testnet runs (`../testnet/TESTNET.md`,
  `ADVERSARIAL-TESTS.md`, `TIMING.md`) used the previous permanent signing
  log. This wallet ran one full cycle on testnet-10
  (`../testnet/live_cycle.py`, log in `../testnet/results/testnet-log.jsonl`):
  the early sweep was refused by rule E, then settle and the sweep of a
  generation-2 deposit were accepted by the node.
- **Rule E's assumptions:** the network's finality rule holds, and at least
  one configured node is honest. With no witnesses configured, one node's
  word decides.
