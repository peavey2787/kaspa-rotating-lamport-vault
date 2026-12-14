# kaspa-rotating-lamport-vault

> **⚠ Experimental — Kaspa Testnet Only — Not Audited or Production Ready.**

A rotating P2SH vault for Kaspa, written in SilverScript. Every spend is
authorized by a **one-time 256-bit Lamport signature**, so security rests only
on hash functions. Each spend rotates the funds to the next key's address.

**Design D**, the main contract, adds a **Toccata covenant lineage** to the
vault. Funds sent to any *earlier* address of the vault can then be swept by
the live vault, and only by it.

Everything here was run against real Kaspa consensus on **testnet-10**
(rusty-kaspa 2.1.0).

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
  - debugger: 377/377 cases and 512/512 bit cases;
  - independent execution check: 129/129 cases and 256/256 bit transactions;
  - rejections attributed to the right rule: 77/77.
- **On-chain adversarial tests:** **0 invalid transactions accepted**. They
  cover merges, splits, forged covenant IDs, replay, double spend, a genuine
  conflicting-spend race, the mass and fee limits, and version 0.

## Repository map

| Path | What |
|---|---|
| `lamport-test/design-d/d-lineage-vault.sil` (+ `.json`) | **Design D contract** and its compiled artifact |
| `lamport-test/design-d/` | Contract composer, Python oracle model, scenario suite, debugger fixtures |
| `lamport-test/design-d/net/` | **`dnet`**: Rust testnet harness (official `kaspa-wrpc-client`, resolver, build/sign/submit) |
| `lamport-test/design-d/testnet/` | Testnet wallet layer, on-chain scenarios, merge/race/timing tests, **results and txids** |
| `lamport-test/wallet/` | Lamport key derivation (`v5_keys.py`), write-ahead signing log, v5 wallet |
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
- Python 3.10 or later (standard library only);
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
- runs the official debugger suites, the cost measurements, the wallet
  tests, the Design D checks, `clippy -D warnings` on the harness, and the
  wallet regression tests.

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
signing logs and the chain state. **Never commit it.** The `.gitignore`
excludes it.

## Security limitations and known issues

- **Not audited.** This is research code for testnet only, and it has never
  been used on mainnet.
- **A Lamport key is one-time.** Signing two different digests with the same
  key leaks it. The wallet enforces one digest per key with a durable signing
  log, so losing the log after signing is unsafe. Back up the log next to
  the seed.
- **The first two addresses (generation 0 / A0 and generation 1 / A1) are
  not safe deposit addresses.** They are unbound, and anyone can attach a
  foreign covenant to them. Only lineage-bound addresses, from generation 2
  on, are safe.
- **Deposits below about 0.0575 KAS** cost more to sweep than they are worth.
- **Sweeps:** at most 7 deposits per transaction. More deposits take
  several sweeps, one per rotation.
- **Funds are stranded on testnet.** A wallet defect, now fixed with a
  regression test, left testnet lineage 1 halted at generation 8; see
  `TESTNET.md`.
- **A foreign-covenant UTXO sent to a bound address** can be swept, which
  ends that foreign covenant. This was not tested on-chain.
- **Limits of the network tests:**
  - both race transactions reached a single node, so a race between nodes
    was not observed;
  - confirmations are shallow and finality was not measured;
  - time-to-block figures are upper bounds with about 1 s resolution.
- **Funding and fees** come from an ordinary Schnorr (P2PK) wallet, which is
  not post-quantum.
