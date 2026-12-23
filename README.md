# kaspa-rotating-lamport-vault

> **⚠ Experimental — Kaspa Testnet Only — Not Audited or Production Ready.**

A rotating P2SH vault for Kaspa, written in SilverScript. Every spend is
authorized by a **one-time 256-bit Lamport signature**, so security rests only
on hash functions. Each spend rotates the funds to the next key's address.

**Design D**, the main contract, adds a **Toccata covenant lineage** to the
vault. Funds sent to any *earlier* address of the vault can then be swept by
the live vault, and only by it.

The contract and the test harness were run against real Kaspa consensus on
**testnet-10** (rusty-kaspa 2.1.0). The Design D wallet (`dwallet/`) is
tested offline against the official engine and ran one full live cycle on
testnet-10 (`design-d/testnet/live_cycle.py`): bootstrap, rotate, a deposit to
an old address refused before finality, then settled and swept by the live vault.

## Approaches in this repository

| Approach | What it is | How it differs |
|---|---|---|
| **v1–v6** (`fee-study/`) | Lamport and Winternitz signature verifiers | Same idea, different encodings; compared for size and fee. Each spend just rotates to the next key. |
| **v5** (`wallet/`) | The leanest Lamport hash-list vault | The baseline that Design D extends. Funds sent to an old address need that old key. |
| **v3** | Chunked Lamport variant | Kept as a fallback if v5's encoding ever has to change. |
| **Design D** (`design-d/`) | v5 plus a covenant lineage | **The main focus.** Deposits to *any* earlier vault address can be swept by the live vault, and only by it. |
| Inbox, LMS (research) | One reusable deposit address; a many-time hash-based signature | Experimental, not reviewed, not run on testnet. |

Current work: optimizing Design D's cost (see
`lamport-test/design-d/OPTIMIZATION-STUDY.md`) without weakening it.

## Key numbers (measured on testnet-10)

| | Size | Min fee | Paid fee | Time to block |
|---|---|---|---|---|
| Rotation (1 in → 1 out) | 45,365 B | 0.0907 KAS | 0.0998 KAS | **~2.7 s** start→confirmed |
| Payment (rotation + payment output) | 45,417 B | 0.0908 KAS | 0.0999 KAS | ~2.7 s |
| Instantiation (genesis S-A + bind S-B, chained) | 2 × 45,365 B | 0.1815 KAS | 0.1996 KAS | ~3–4 s excluding RPC connection time |
| Each additional swept deposit | +28,761 B | +0.0575 KAS | | |
| Max sweep, live vault + 7 deposits | 246,692 B | 0.4934 KAS | 0.5000 KAS | |

- **Compute mass:** 59,135 per rotation, 12 % of a block's compute limit.
- **What caps a sweep at 7 deposits:** transient mass, 986,768 against the
  1,000,000 limit, together with the contract's `MAX_FEE` of 0.5 KAS. An
  8-deposit sweep was rejected by the node.
- **Witness per spend:** 16,384 B of Lamport data, plus the 32-byte next
  root.
- **Contract artifact:** `lamport-test/design-d/d-lineage-vault.json`,
  sha256 `98647e8c27593888803510a7b32d57f14fb1aaff86bb02fba3fb0defc4ba513d`.
- **Local verification:**
  - debugger: 383/383 cases and 512/512 bit cases;
  - independent execution check: 135/135 transactions and 256/256 bit transactions;
  - rejections attributed to the right rule: 80/80;
  - Design D wallet: 39 regression tests, 14 of them for sweep finality
    (R7).
- **On-chain adversarial tests:** **0 invalid transactions accepted**. They
  cover merges, splits, forged covenant IDs, replay, double spend, a genuine
  conflicting-spend race, the mass and fee limits, and version 0.

## Repository map

| Path | What |
|---|---|
| `lamport-test/design-d/d-lineage-vault.sil` (+ `.json`) | **Design D contract** and its compiled artifact |
| `lamport-test/design-d/` | Contract composer, Python oracle model, scenario suite, debugger fixtures |
| `lamport-test/design-d/net/` | **`dnet`**: Rust testnet harness (official `kaspa-wrpc-client`, resolver, build/sign/submit) |
| `lamport-test/design-d/dwallet/` | **Design D wallet**: rolling journal, deterministic transactions, recovery from the UTXO set, sweep finality (`finality.py`) |
| `lamport-test/design-d/testnet/` | Testnet wallet layer, on-chain scenarios, merge/race/timing tests, **results and txids** |
| `lamport-test/wallet/` | Lamport key derivation (`v5_keys.py`); the v5 wallet and its signing log |
| `lamport-test/fee-study/` | v1–v6 Lamport and Winternitz variants. **v5** is the baseline that Design D extends; **v3** is the fallback |
| `lamport-test/measure/` | Rust: official script engine and mass calculator for cost measurements |
| `ARCHITECTURE.md` | How the pieces fit together |

## Evidence

- [`TESTNET.md`](lamport-test/design-d/testnet/TESTNET.md): end-to-end run.
  Bootstrap, rotations, payments, multi-generation sweeps and the maximum
  sweep, plus defects found and limitations.
- [`ADVERSARIAL-TESTS.md`](lamport-test/design-d/testnet/ADVERSARIAL-TESTS.md):
  covenant merge, split and forgery tests, and the conflicting-spend race,
  with exact txids and node responses.
- [`TIMING.md`](lamport-test/design-d/testnet/TIMING.md): time per phase.
- [`results/testnet-summary.md`](lamport-test/design-d/testnet/results/testnet-summary.md):
  every txid, mass and fee, generated from the raw node log
  `results/testnet-log.jsonl`.
- [`DESIGN-D.md`](lamport-test/design-d/DESIGN-D.md): contract rules,
  the test matrix and local cost measurements.

## Reproduce

**Prerequisites:**

- Rust 1.94 or later;
- Python 3 (standard library only; tested with 3.14);
- git.
- The official SilverScript compiler (tag `v1.0.2`), cloned *inside* this
  repository as `silverscript-master/`. The `.gitignore` already excludes it.
  The `cargo update` line below moves that tag's lockfile from `kaspa-hashes`
  2.1.0 to the official 2.1.1 patch, because 2.1.0's assembly build fails on
  Windows/MSVC.

### Windows

```powershell
git clone https://github.com/peavey2787/kaspa-rotating-lamport-vault
cd kaspa-rotating-lamport-vault
git clone --depth 1 --branch v1.0.2 https://github.com/kaspanet/silverscript silverscript-master
cargo update --manifest-path silverscript-master/Cargo.toml -p kaspa-hashes --precise 2.1.1
.\run-all-windows.cmd
```

### Linux

```bash
git clone https://github.com/peavey2787/kaspa-rotating-lamport-vault
cd kaspa-rotating-lamport-vault
git clone --depth 1 --branch v1.0.2 https://github.com/kaspanet/silverscript silverscript-master
cargo update --manifest-path silverscript-master/Cargo.toml -p kaspa-hashes --precise 2.1.1
./run-all-linux.sh
```

**What `run-all` does:**

- compiles every contract with the official compiler;
- regenerates the large test fixtures, which are not committed;
- runs the official debugger suites, the cost measurements, the v5 wallet
  tests and the Design D checks;
- builds `dnet` (`clippy -D warnings`) and runs the testnet-layer and
  Design D wallet regression tests.

It runs offline and needs no node.

### Testnet runs (optional; these spend testnet KAS)

```powershell
cd lamport-test\design-d\net; cargo build --release; cd ..\testnet
..\net\target\release\dnet funder state\funder.key   # prints the funding address: fund it from the testnet-10 faucet
py -I -B run_testnet.py      # end-to-end sequence and adversarial tests (resumable)
py -I -B merge_tests.py      # covenant merge / split / forgery
py -I -B race_test.py        # conflicting-spend race (disposable lineage)
py -I -B timing_test.py 501  # timing; any unused account number
py -I -B summarize.py        # regenerate results/testnet-summary.md
```

On Linux, use `python3` and forward slashes.

The scripts create `state/`, which holds the seed, the funder key, the
journals and the chain state. **Never commit it.** The `.gitignore`
excludes it.

## Security limitations and known issues

- **Not audited.** This is research code for testnet only, and it has never
  been used on mainnet.
- **Back up the seed; note the lineage id C.** Nothing else needs a
  backup. Lamport keys are one-time: signing two different transactions
  with one key lets others forge. The wallet writes each digest to a small
  local journal *before* signing, and it only rebroadcasts what it has
  signed. Transactions are deterministic, so a restart rebuilds the same
  digest. `settle()` removes entries once the live output is final by the
  rule below.

  If the journal is lost, the wallet refuses to sign until `recover()`
  rebuilds it from the chain. The live generation stays locked until you
  confirm that no signed transaction exists outside the wallet. See
  [`WALLET-D.md`](lamport-test/design-d/dwallet/WALLET-D.md).
- **Deposits are swept only once they are final (R7).** A sweep signs over
  its deposits. If a deposit were reorganized out after the sweep was
  signed, that sweep could never confirm. The live key could not sign
  anything else without being reused. So before any key signs, the wallet
  requires every deposit to pass [`dwallet/finality.py`](lamport-test/design-d/dwallet/finality.py)
  rule E. The same rule decides when journal entries roll off.

  **Rule E:** on the node and on every configured witness node
  (`DNET_RPC_URL`), the wallet asks in this order:
  - `GetServerInfo`: network, synced, UTXO index;
  - `GetBlockDagInfo.pruningPointHash`, then that block's header
    `daaScore` (P);
  - only then the UTXO entry.

  The entry's `blockDaaScore` must be below P on every node, and every node
  must return an identical entry. Any error, disagreement or missing field
  refuses the whole batch, with nothing signed.

  **Why this is enough:** the `blockDaaScore` is that of the chain block that
  accepted the deposit. DAA score strictly increases along the chain, and
  the pruning point lies below the finality point, which the node never
  reorganizes past (kaspa-consensus 2.1.0).

  **The cost is a wait:** about **30–42 hours** after acceptance (39 h
  observed on testnet-10), not the 12-hour finality window. The pruning point
  trails finality and advances once per finality epoch.

  **Assumptions:** the network's finality rule holds, and at least one
  configured node is honest.
- **Setup needs care: A0 and A1 are not deposit addresses.** The vault binds
  to its covenant lineage only at generation 1 → 2. Coins sent to A0 or A1,
  other than the setup transactions themselves, cannot be swept. Only the
  already-used key 0 or 1 could move them, and reusing it would expose it,
  so the wallet refuses: treat such coins as stuck.
- **After setup, mistaken deposits are recoverable.** Coins sent to *any*
  earlier bound address (generation 2 onward) can be swept by the live
  vault, up to **7 deposits per transaction**. More just take more sweeps.
  Deposits below about 0.0575 KAS cost more to sweep than they are worth.
- **A foreign-covenant UTXO sent to a bound address** can be swept, which
  ends that foreign covenant. Tested locally (A34), not on-chain.
- **Limits of the network tests:**
  - both race transactions reached a single node, so a race between nodes
    was not observed;
  - confirmations are shallow. One deposit crossed the finality boundary
    and was swept on-chain (txid `9561038b…55f1`), with `DNET_RPC_URL` at
    the user's own kaspad and the public resolver as witness. That is a
    single run, not a stress test;
  - time-to-block figures are upper bounds with about 1 s resolution.
- **Funding A0** uses an ordinary Schnorr (P2PK) wallet, which is not
  post-quantum. After that the vault pays its own fees; no Schnorr key is
  needed.

## Ways funds can be stranded or lost

Every known way, for this repository's Design D vault and wallet.
**Lost** means no one can recover the funds, or someone else can take them.
**Stranded** means they stay put until something outside the wallet
changes. **Delayed** means the wallet can still move them later.

| # | What happens | Outcome | Guard |
|--:|---|---|---|
| 1 | **The seed is lost.** | **Lost**: every generation and every unswept deposit | Back up the seed. Nothing else can rebuild the keys |
| 2 | **One generation's key signs two different transactions.** For example, two wallets run the same seed and account, an old journal backup is restored, or a quarantine is released on a false statement | **Lost**: anyone who sees both signatures can forge a spend of that generation | The journal commits one digest per generation before signing. Only ever run one wallet per seed and account |
| 3 | **A signed transaction exists outside the wallet and the journal is lost.** | **Stranded**: `recover()` quarantines the live generation. Releasing it on a false statement leads to #2 | Keep the journal. Release only when certain |
| 4 | **Coins are sent to A0 or A1** other than by the setup transactions | **Stranded permanently**: only the spent key 0 or 1 could move them, and the wallet refuses to reuse it | Never deposit to A0 or A1 |
| 5 | **Coins are sent to another vault's or lineage's address**, or to a mistyped one | **Lost** to this vault: this lineage cannot sweep them | Check the address |
| 6 | **A signed vault transaction never confirms.** For example, a deposit it sweeps is reorganized out, or the fee it carries stops being enough | **Stranded** at that generation: the fee is fixed at signing, and re-signing would reuse the key (#2). Rule E prevents the reorganization case unless every configured node lies or finality is violated. A fee shortfall can only be waited out | Rule E; rebroadcast with `rebroadcast()` |
| 7 | **The network's minimum fee for one rotation rises above the contract's `MAX_FEE` (0.5 KAS)**, which is fixed in the contract | **Stranded**: no valid spend exists until fees fall | Today's rotation needs about 0.09 KAS |
| 8 | **A deposit is worth less than the cost of sweeping it** (about 0.0575 KAS) | **Stranded** as dust: sweeping costs more than it returns | Don't send dust |
| 9 | **A foreign-covenant UTXO is sent to a bound address** | Swept into the vault, which ends that foreign covenant: a loss to its owner (A34, tested locally only) | — |
| 10 | **Coins sit in the funder's Schnorr (P2PK) key** before they fund A0 | Exposed to a future quantum attacker, like any Schnorr address | Fund A0 and bootstrap promptly |
| 11 | **A deposit is not yet final by rule E** (about 30–42 h) | **Delayed**: cannot be swept yet | Wait |
| 12 | **No node, or not every configured node, can show the evidence.** For example, nodes are unavailable, unsynced, on the wrong network, without a UTXO index, or disagree | **Delayed**: sweeps and `settle()` refuse | Use your own nodes |
| 13 | **More than 7 deposits are waiting** | **Delayed**: takes several sweeps, each a full vault spend | — |
| 14 | **A deposit goes to an address of a generation not yet reached** | **Delayed** until the vault reaches that generation; the wallet then accepts it as a sweepable address (generation ≤ live). Not tested on-chain or in the contract suite | Deposit only to addresses the wallet has shown you |
| 15 | **The lineage id C is lost** | **Delayed**: an indexer can find it again from A0's history | Write C down; it is public |
| 16 | **A node lies during a seed-only recovery** | **Delayed** or wrongly quarantined: recovery has nothing to check the node against | Recover against your own node |
| 17 | **A defect in the contract, the compiler or the wallet** | Unknown: this code is **not audited** | Testnet only |

