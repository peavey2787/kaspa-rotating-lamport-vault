# Architecture

> Experimental — Kaspa Testnet Only — Not Audited or Production Ready.

## The vault

The vault is a P2SH script `LamportLineageVault(root, lineage)`:

- `root` commits to a 256-bit Lamport public key, as a two-level SHA-256
  hash list.
- `lineage` is a Toccata covenant id, or zero while the vault is unbound.

```
generation g address  ──spend(sig_g, opposite_g, root_{g+1})──►  generation g+1 address
        (key g, used once)                                           (key g+1)
```

**Spending (`spend`).** The witness is 8,192 B of revealed secrets plus
8,192 B of opposite hashes, followed by `nextRoot`.

- **What is signed:** the Lamport message is `txDigest()`, a SHA-256 over the
  version, lock time, subnetwork, gas, payload and active input index, plus
  every input (outpoint, sequence, amount, scriptPubKey, covenant id) and
  every output (value, scriptPubKey, covenant id). The format is in
  `TX-DIGEST-FORMAT.md`.
- **Binding:** because the signature covers the whole transaction, it can't
  be moved to a different one.

**Successor rule.**

- There are 1–2 outputs.
- Output 0 is the next state `{nextRoot, lineage}`, and `nextRoot != root`.
- Output 1, if present, is a payment and carries no covenant.
- The fee is at most `MAX_FEE`, 0.5 KAS.

## Lineage (Design D)

| Step | Input 0 | Rule |
|---|---|---|
| **S-A** genesis | A0, no covenant, `lineage = 0` | output 0 must be a *new* covenant genesis C, whose id consensus recomputes from the outpoint |
| **S-B** bind | A1 carries C, `lineage = 0` | the successor's script commits `lineage = C` |
| **S-C** live | carries C, `lineage == C` | a rotation or payment; C continues only into output 0 |

The covenant checks in S-B and S-C are:

- **X2:** exactly one input carries C, so no merge.
- **X3:** exactly one output carries C, and it is output 0, so no fork.
- **X4:** output 0 is authorized by input 0.

**Sweeping (`sweep`).** `sweep()` lets any input at index ≥ 1 sitting on a
lineage-C address be spent, but **only when input 0 carries C**, meaning the
live vault is spending in the same transaction (rules W1–W3). That spend's
Lamport signature covers every swept input. So a late deposit sent to an old
bound address is recoverable by the live vault and by nothing else; its own spent key cannot
move it (scenarios L1, L2). A0/A1 are different: their keys still can (L3–L5), so the wallet
never lets them sign again.

**What consensus does and does not enforce.** Consensus (`covenants.rs`)
neither limits merges nor forks, and any input can create a genesis.
X2/X3 are therefore enforced by the contract, and were confirmed on-chain
(`ADVERSARIAL-TESTS.md`).

## Software

```
.sil ──silverc (official)──► artifact .json
                                 │
  Python                         ▼                     Rust (official crates)
  d_model.py   oracle: digest, Lamport, scripts   measure/     TxScriptEngine + MassCalculator
  v5_keys.py   HMAC(seed, account, gen) keys      design_d.rs  shared tx builder + verdicts
  dwallet      journal, deterministic tx, recovery net/ dnet    wRPC via resolver: utxos, submit,
  tn_wallet    fee cap before signing, state                   mempool, funder (P2PK), covenant txs
  run_testnet / merge_tests / race_test / timing_test  ──JSON record──►  dnet submit
```

**Every testnet transaction:**

1. The Python side builds it from the oracle model.
2. The fee is decided and capped *before* signing.
3. The key is committed to that one digest: the recorded runs used the permanent signing log; the harness now uses the pending journal (`dwallet/journal.py`).
4. The Lamport key signs.
5. `dnet submit --dry-run` validates it with the official engine and mass
   calculator.
6. `dnet submit` broadcasts it.
7. The script polls the UTXO index for the output and its covenant id.

The node's verdicts are appended verbatim to `results/testnet-log.jsonl`.

## Validation layers

| Layer | Tool | Scope |
|---|---|---|
| Compile | official `silverc` v1.0.2 | every variant compiles |
| Debugger | official `silverscript-cli-debugger` | 383 cases + 512 bit cases (Design D) |
| Independent engine | `measure` `dvault` (kaspa-txscript 2.2.0) | 135 txs + 256 bit txs; 80/80 rejection attributions |
| Wallet | `test_lifecycle.py` (v5), `test_tn_wallet.py`, `dwallet/test_dwallet.py` (Design D) | key reuse, journal integrity, determinism, reorganization, recovery, sweep finality (rule E), fee and mass caps, disposable-key guard |
| Network | testnet-10, node 2.1.0 | see `TESTNET.md`, `ADVERSARIAL-TESTS.md`, `TIMING.md` |
