# v5 vault wallet: lifecycle reference implementation

This folder holds a recoverable wallet for the v5 vault. It runs against a
simulated network, and every vault transaction is validated by the official
Kaspa engine and mass calculator. The wallet does not change the contract or
its spending rules. It is a reference implementation and test harness, not a
production wallet: it has no node connection, no encrypted storage and no
user interface.

| File | Responsibility |
|---|---|
| `v5_keys.py` | Master seed → per-generation one-time keys (V5-KEY-FORMAT.md §2.2). Root and signature use the study oracle's code. |
| `signing_log.py` | Write-ahead signing log: one digest per generation, forever. |
| `vault_contract.py` | Loads only the suite-pinned v5 artifact and builds each generation's redeem script from the ABI state span. |
| `engine.py` | Calls `vault-exec`: official engine, masses, minimum fee, v1 transaction id. |
| `network.py` | Simulated UTXO set, mempool and script-history index. |
| `vault_wallet.py` | The wallet: funding, spending, rebroadcast, recovery. |
| `test_lifecycle.py` | The lifecycle test suite. It also exports the executed transactions for a debugger replay. |

## Model

An account is a chain of generations g = 0, 1, 2, … The vault UTXO of
generation g is locked to `root(g)`. Spending it moves the whole balance,
less any payment and the fee, to the next generation's vault (output 0, root
`root(g + 1)`), which is what the contract enforces. Each generation's key
signs exactly one transaction.

## Rules the wallet enforces

1. **Deterministic keys.** `s[g][i][b] = HMAC-SHA256(seed, "KaspaLamportVault/v5/secret" ‖ u32be(account) ‖ u32be(g) ‖ u16be(i) ‖ u8(b))`.
   The seed is at least 32 bytes. The seed alone recovers every key.
2. **Commit before signing.** Before any signature exists, the wallet appends
   `(account, g, digest, unsigned tx)` to the signing log and fsyncs it.
   * A later request with the same digest reproduces the identical
     signature, which reveals nothing new.
   * Any other digest raises `KeyReuseError`.
3. **Retirement.** Generations found spent during a seed-only recovery are
   retired: every digest is refused.
4. **Check everything before signing.** Fee, mass limits and balance are
   checked before the log write, so a refused spend never commits a key.
   * **Fee.** The fee is the minimum relay fee plus 10 %, rounded up to 1,000
     sompi. The minimum comes from `vault-exec preflight` with a placeholder
     witness of the real size. Size, and therefore the minimum fee, does not
     depend on the witness contents.
   * **Fee cap.** A fee above `MAX_FEE` (0.5 KAS, unchanged) is refused.
   * **Mass limits.** Compute, transient and storage mass must be within the
     mainnet block limits. A payment output that is too small fails here,
     because of KIP-9 storage mass.
5. **No fee bumping by re-signing.** That would be key reuse. A stuck
   transaction can only be rebroadcast as it is (`rebroadcast()`), or bumped
   by a child (CPFP) that spends the successor, which is the next
   generation's one spend.
6. **One output per generation.** A generation's key can sign only one
   transaction, and that transaction can spend only one vault input: each
   input's digest commits to its own index, so two vault inputs would need two
   signatures.
   * If the live generation holds more than one output, the wallet refuses to
     choose.
   * Outputs paid to already-used generations are reported by `stranded()`
     and never signed for.
   * A vault address receives exactly once: `funding_script()` refuses
     generation 0 after first use. Top-ups belong in a new account chain.
7. **Pinned artifact.** `VaultContract` refuses any `.sil` or artifact whose
   SHA-256 differs from `../fee-study/results/artifact-manifest.json`. The
   suite step writes that manifest only after the full security suite passed.

## Transaction id stability

A v1 transaction id hashes neither the signature scripts nor the mass
commitments, compute budgets included. See `id_v1` in rusty-kaspa
`consensus/core/src/hashing/tx.rs`. Everything the id does hash is also in the
signed digest. So once the digest is fixed, the successor outpoint
`(txid, 0)` is fixed too. A relayer cannot change it by re-encoding the
witness or altering the compute budget: an altered budget either still
validates under the same id or fails.

## Recovery

`recover()` on a fresh log does the following:

1. Walks the chain from generation 0, using the node's script history: a
   generation is used once its vault address has received.
2. Finds the live generation.
3. Retires every earlier generation.
4. If the mempool holds a pending spend of the live vault output, recomputes
   that transaction's digest and commits the live generation to it. The only
   signature it can then produce is the one already published, so
   `rebroadcast()` is safe.

**Residual risk (documented, not solvable by the wallet).** Suppose a
signature for the live generation left the device, but is neither in the
mempool nor in the signing log, and the device is then lost. A seed-only
recovery cannot know about it, and signing a new transaction would create a
second signature for that generation. Two mitigations:

* Back up the signing log. It contains no secret material.
* Before spending after a seed-only recovery, wait until any transaction
  broadcast before the loss has had time to confirm.

## What the lifecycle tests prove (`test_lifecycle.py`)

| Test | Property |
|---|---|
| `Derivation.test_matches_specification_kat` | Python derivation equals the `v5ref wallet-kat` block of V5-KEY-FORMAT.md §8.2. That block comes from an independent Rust implementation with its own RFC 2104 HMAC. |
| `Derivation.test_deterministic_and_distinct` | Same input gives the same key. Thirty-two generations across two accounts give distinct roots. |
| `Lifecycle.test_create_rotate_and_spend_repeatedly` | Funding, one rotation and seven payments. Each one: engine pass, minimum fee ≤ fee ≤ MAX_FEE, balance conserved, successor at `(txid, 0)` of the next generation. Each generation signs one digest, and no revealed secret repeats across generations. |
| (same) replay case | Generation 6's published witness against generation 7's vault is rejected by the engine, and later by the debugger. |
| `Lifecycle.test_fee_and_mass_policy_refuse_before_signing` | A storage-mass violation and an over-spend are refused with no log entry. |
| `KeyReuse.test_second_digest_refused_same_digest_identical` | A second digest is refused, both through `spend()` and directly at the log. Re-signing the same digest is byte-identical. |
| `KeyReuse.test_log_survives_restart_and_crash_before_broadcast` | After a crash between the log write and the broadcast, the restarted wallet refuses a new spend and rebroadcasts the logged transaction. |
| `KeyReuse.test_double_spend_of_spent_generation_rejected_by_network` | A spent vault output cannot be spent again. |
| `Recovery.test_seed_only_recovery_retires_spent_generations` | Seed-only restore finds the live generation, retires the earlier ones, and keeps spending. |
| `Recovery.test_recovery_adopts_pending_spend` | Seed-only restore adopts a mempool spend and rebroadcasts it after mempool eviction. It never signs a different one. |
| `Recovery.test_deposits_to_used_or_occupied_generations_are_never_signed` | Rule 6: stranded deposits are reported, and a doubly funded live generation is refused. |
| `ArtifactPin.test_modified_artifact_refused` | Rule 7. |

The debugger replay of `results/lifecycle.test.json` is run by
`run-all-*`. It shows two things:

* The official SilverScript debugger, compiling the `.sil` itself, accepts
  every wallet transaction and rejects the replay.
* The successor scripts the wallet builds from the pinned artifact's state
  span equal the compiler's own instantiation. `validateOutputState` would
  reject any difference.

## Not covered

* A real node or network. No broadcast to Testnet-10 or mainnet has been made
  (see ../MAINNET-COMPATIBILITY.md §6).
* Seed encoding. BIP-39 mnemonics, seed encryption and storage at rest are
  out of scope.
* Fee-rate estimation under congestion. The wallet pays minimum + 10 %.
