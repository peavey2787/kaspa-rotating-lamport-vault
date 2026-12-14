# Design D: on-chain covenant-merge and conflicting-sweep tests (testnet-10)

**Network.** `testnet-10`, rusty-kaspa node `2.1.0`, synced, UTXO index on.
Nodes were reached through the public resolver (official `kaspa-wrpc-client`
2.1.0): `vector-10.kaspa.green`, `alpha-10.kaspa.stream` and
`quark-10.kaspa.red`. The runs took place on 2026-12-14 between 04:40 and
04:49 UTC, at virtual DAA scores of about 648.87 million.

**Unchanged.** The contract `d-lineage-vault.json` (sha256
`98647e8c27593888803510a7b32d57f14fb1aaff86bb02fba3fb0defc4ba513d`) is
unchanged. v5 and v3 still match their pinned manifests.

**Evidence.** Raw node answers are in `results/testnet-log.jsonl`, with event
kinds `cov`, `submit`, `confirmed`, `merge-final-state`, `race-precheck` and
`race-outcome`. The run logs are `results/merge.log` and `results/race.log`.

## What consensus enforces (source)

The rules are in `kaspa-txscript` `covenants.rs`, in
`CovenantsContext::from_tx`.

- **Covenant inputs.** Every input that carries covenant id X is listed under
  X. Consensus sets **no limit** on how many inputs carry X.
- **Continuations.** An output bound to X is a continuation if its
  authorizing input carries X. Consensus sets **no limit** on how many outputs
  continue X either.
- **Genesis.** Any other binding is treated as a genesis. Its id must equal
  `covenant_id(authorizing outpoint, the group's outputs)`, otherwise the
  node returns `WrongGenesisCovenantId`.
- **Any input can create a genesis**, including a plain P2PK input. A
  genesis group may contain several outputs.
- **What this means for Design D.** Consensus neither prevents merges nor
  forks. Design D has to forbid them in its own script:
  - `requireSingleContinuation` (X2–X4) requires exactly one input and one
    output carrying the id, with output 0 authorized by input 0;
  - `sweep` (W1–W3) only lets an input be spent when input 0 carries this
    address's lineage.

Two things follow. A second UTXO carrying the **real** lineage id cannot be
created: a fork is rejected by X3, and a forged genesis fails the hash check.
A second UTXO carrying **some** id G *can* be created, through a multi-output
genesis group. That is how the merge preconditions below were built, using
legitimate transactions.

## Test 1: covenant merging

### Setup (all accepted and confirmed; covenant id checked via the node's UTXO index)

**Genesis transaction** `ef76804a9f912a01661bce1b6799f322fc7604ddacf9c13561908894db758ccd`:

- **Authorizer:** a single funder (P2PK) input,
  `cba3c029…914f:1`, authorizes three genesis groups.
- **Group G = `c7ee57c28e4e70a9e47f73966dbab9450a198b7e0ac0ac01d3356670b5cf750f`:**
  outputs 0–3, each 2 KAS. Each output sits at an **unbound** Design D
  address (lineage 0, generation 1) of sacrificial accounts 201, 202, 203
  and 204.
- **Group GB = `47638615…6558`:** outputs 4 and 5, 0.5 KAS each, at the
  funder's address.
- **Group GC = `77e2f936…0f85`:** output 6, 0.5 KAS, at the funder.
- Confirmed in the block at DAA 648,871,130.

**Binding transactions (S-B).** Each one binds one G output to a live Design
D vault that carries G at generation 2 of its account. Each is a genuine
owner signature, and all four were accepted.

| Account | S-B txid | Confirmed at DAA |
|---|---|---|
| 201 | `71f555fcb5106f91f9930b7b83d7010795c8600d88b11dabbf8dd9d0bdbc1f49` | 648,872,085 |
| 202 | `adc7e3cb026e9cc11285df262494547a453b7fa67c1285c7d633c3accd51a76f` | 648,872,505 |
| 203 | `7eae87ddcd0af469a90d80e5c330355cd22a6f942e7a906d0ec2192b10ebb740` | 648,872,742 |
| 204 | `793e52baf0db5fd6abee069c27bc1279a15f9a3ad42adba9b2390df93abc6a2c` | 648,872,770 |

The result is **four live, bound Design D vaults that all carry the same
covenant id G**: the same-id precondition, constructed on-chain.

### Consensus controls (funder P2PK; no Design D script runs)

| Case | Structure | Node |
|---|---|---|
| Same-id merge | Inputs: `ef76…:4` (GB), `ef76…:5` (GB), plus a plain fee input. Outputs: output 0 = 1 KAS continuing GB, authorized by input 0; change. | **Accepted.** txid `e553c6c05b0ec9d9ab664781d996e06e7b1e844899ed58f7d153218a9d00cee8`, block DAA 648,871,587. Output 0 carries GB. |
| Different-id merge | Inputs: `e553…:0` (GB), `ef76…:6` (GC), plus a fee input. Outputs: output 0 = 1.5 KAS continuing GB; change. GC is ended. | **Accepted.** txid `495f4ac046a89efcf2cd1a1f07672d2099eb11b58632395fee65f301edfc7eed`, block DAA 648,872,029. |

Both controls were accepted, which shows that **consensus itself permits
merging** inputs with the same id and with different ids. Any rejection
below therefore comes from Design D's script.

### Merge, split and forgery attempts

Each Design D attempt below is owner-signed. The live G vault's one-time key
signs exactly that one invalid digest, through the normal signing log, so
the Lamport check passes and only the covenant rules can reject. Fee 0.2 KAS
each.

| # | Case | Structure | Local verdict per input | Node verdict (stage) |
|---|---|---|---|---|
| M1 | Two inputs with the **same id** merged into one continuation | in0 = vault 201 `71f5…:0` (G, spend); in1 = vault 202 `adc7…:0` (G, sweep). out0 = vault 201 generation-3 address continuing G, value of both minus fee. | in0 **fail** (X2: `OpCovInputCount(G) == 1`); in1 pass (sweep: input 0 carries G) | **Rejected. Script.** `cff7de1587288cbdf4c05ee009bf1971cf52e44ed87f0cc91c1e05dcd4e8ed9d`: "failed to verify the signature script: script ran, but verification failed" |
| M2 | **Different ids**: a G vault absorbs the real lineage-2 live vault | in0 = vault 202 (G, spend); in1 = lineage-2 live vault `7495e7e1…:0` (C2 = `2df1bac7…a0af`, sweep; no lineage-2 key used). out0 continues G with both values. | in0 pass; in1 **fail** (W3: input 0 does not carry C2) | **Rejected. Script.** `db7a751a3b7da8d19c2ec69d6508c4e4a92160141168d1a54c727bf4d98c1638`, same reason |
| M3 | Both lineages in one transaction, each continuing | in0 = vault 203 (G, spend); in1 = lineage-2 vault (C2, sweep). out0 continues G; out1 continues C2, authorized by input 1. | in0 **fail** (`requireNoCovenant(1)`); in1 **fail** (W3) | **Rejected. Script.** `a4add82d2613bf370db29d0688954845d36fb000d8c9456cb5ecdc3ab9f50384` |
| M4 | **Split**: a live vault continues G into two outputs | in0 = vault 204 (G, spend). out0 and out1 both continue G, authorized by input 0. | in0 **fail** (X3: `OpCovOutputCount(G) == 1`) | **Rejected. Script.** `15698d8295b3bfa1a2871a566ca45431eb7b3c76ff5b6b4517d271760bfff1ff` |
| M5 | **Duplicate the real lineage**: a plain input authorizes an output claiming C2, at lineage 2's live address | in0 = plain funder `ef76…:7`. out0 = 1 KAS, bound to C2, authorized by input 0. | n/a (P2PK) | **Rejected. Consensus (covenant).** `98e7340a755d1e71ad3abfb8074a5ac355dbd6881f448fe5a96df63215d6176b`: "covenants error: input #0 and outputs with covenant id 2df1bac7… do not correspond to the expected genesis hashing" |
| M6 | Same as M5, but the authorizer carries a *different* covenant (GB) | in0 = `495f…:0` (GB). out0 claims C2, authorized by input 0. | n/a | **Rejected. Consensus (covenant).** `1018f344283c38323fb6b38428f113354229ebef86540e4635575f8cab9a2f48`, same reason |

The fork of a **real** lineage was already rejected on-chain in the first
run (owner-signed X3 on a sacrificial lineage; `TESTNET.md`).

**Afterwards** (node UTXO index, DAA 648,873,629):

- the four G vaults are still unspent at their generation-2 outpoints;
- the lineage-2 live vault `7495e7e1…:0` (C2) is unchanged;
- no generation-3 output of any of them exists;
- **no invalid transaction was accepted or confirmed**
  (`merge-final-state`: `as_expected: true`).

### What Test 1 establishes

- **Same id (M1): demonstrated on-chain.** Consensus accepts same-id merges
  (control). Design D's X2 rejects them, even when the second input's own
  sweep rule approves.
- **Different ids (M2, M3): demonstrated on-chain** for two Design D
  lineages. Each one's sweep W3 refuses to be spent next to another
  lineage's live vault. Consensus itself accepts different-id merges
  (control).
- **Split (M4): demonstrated on-chain** (X3).
- **Duplicating the real lineage (M5, M6): impossible to construct, shown
  with node evidence.** A non-continuation binding to C2 is a genesis, and
  it fails the hash check. Together with the earlier X3 fork rejection, this
  shows that a second C2 UTXO cannot exist. So a same-id merge **of the real
  lineage** cannot even be attempted: there is no second C2 input to merge.
  M1 tests the same rule on a lineage whose duplication was possible.

**Behaviour to note (not a defect).**

- S-B binds whatever covenant input arrives at an unbound address. Anyone
  can therefore create covenant UTXOs at a user's unbound (generation 0 or
  1) addresses, and the four G vaults above are exactly that.
- Their id is not the user's C, so the wallet, which tracks only the C from
  its own S-A, never treats them as its lineage. This is consistent with the
  rule that the first two unbound addresses are never safe deposit
  addresses.
- A foreign-covenant UTXO deposited at a *bound* address would be sweepable
  (W3 checks only input 0). That would end the foreign covenant inside the
  user's own signed transaction, without merging into C. I did not run this
  case.

## Test 2: genuine conflicting-sweep race

**Disposable lineage.** Account 301 uses its **own random seed**
(`state/disposable-race-seed.hex`), its own signing log and its own chain
state. The normal wallet's seed and signing log were not used or modified.

- **Lineage setup:**
  - A0: `f82e3309f51fceb3bc2a2111b7a5af2a9ba6d61f8357cb58887e6b672ab99ffd`, 4 KAS;
  - S-A: `a961073ebd9ea797c5c97c372739bab9404d8d545b0ebad297de92568c08abda`;
  - S-B: `f2b7547642811c0fd5bc303bc57a0f5b40faced7b5cf4951ce100f762b86c621`,
    chained on the unconfirmed S-A, confirmed at DAA 648,873,997;
  - covenant id C = `b33b6c5b51f704b2745d86b8b16043aa6dc6ffe77634b0d6b0c96866654e4a9c`.
- **Contested outpoint:** `f2b75476…c621:0`, 3.80038 KAS, carrying C, at
  generation 2.

**The two spends**, both of outpoint `f2b75476…c621:0`:

| | A: rotation | B: rotation + payment |
|---|---|---|
| txid | `1c07c59fe8f706680c5a0946c67b2ec5fbb7cec9211ba9837600c0b1ea4de866` | `d370b6da04891fee45b43d02715f4aca4635214044f69566f397b879fc326b4c` |
| outputs | out0: generation-3 address, carrying C, 3.70057 KAS | out0: generation-3 address, carrying C, 2.70046 KAS; out1: 1 KAS to the funder |
| Lamport digest | `c6369ef5…0c626` (normal signing log) | `ab1be9cf…69eb` (`compromise_sign`) |
| local verdict, before submission | pass; fee 0.09981 ≥ minimum 0.09073 ≤ MAX_FEE | pass; fee 0.09992 ≥ minimum 0.09083 ≤ MAX_FEE |

**Key compromise, recorded.**

- Signing B made the account 301 generation-2 key sign two digests. It is
  recorded in `state/disposable-race-COMPROMISED.jsonl` as
  `PERMANENTLY COMPROMISED`; that file holds digests only, no secrets.
- Generations 3–10 of account 301 are retired in its signing log. The
  disposable lineage is never to be used again.
- The bypass (`race_test.compromise_sign`) refuses every wallet other than
  the disposable one, and every account other than 301. Regression tests in
  `test_tn_wallet.py` check this, and also that the normal signing path
  still refuses a second digest.

**The race.**

- Both submissions were launched at the same moment, as two separate harness
  processes, each with its own resolver connection. The resolver gave both
  the same node, `vector-10.kaspa.green`.
- A got its answer 1.25 s after launch: **accepted**.
- B got its answer 1.40 s after launch: **rejected at the mempool**:
  "output (f2b7547642811c0fd5bc303bc57a0f5b40faced7b5cf4951ce100f762b86c621, 0)
  already spent by transaction 1c07c59f… in the mempool".

**After the race.**

- **Winner.** A was accepted in the block at DAA 648,874,247, with 797 DAA
  confirmations when checked on `quark-10.kaspa.red`. Its successor
  `1c07…e866:0` carries C at the generation-3 address with lineage C, so
  the Design D lineage rules hold.
- **Loser.** B is not in the mempool (`get_mempool_entry`: null). Neither of
  its outputs exists in the UTXO index.
- **Loser resubmitted** after A confirmed: **rejected, UTXO stage**: "is an
  orphan where orphan is disallowed", because its input is spent.

### What Test 2 establishes

- **Demonstrated on-chain.** Two distinct transactions, each valid on its
  own, were submitted against the same unspent outpoint. Exactly one was
  accepted and confirmed. The other was rejected as a mempool double spend
  while the source was still unspent on chain, and is no longer valid after
  the winner confirmed.
- **What it does not show.** Both submissions reached the same node, so the
  conflict was settled at mempool admission. Two different nodes each
  admitting one spend and the DAG picking a winner was not observed. Testing
  propagation across nodes was out of scope.

## Defects and unexpected behaviour

- **Contract:** no defect found, and the contract is unchanged.
- **Harness defect (fixed).** `dnet`'s coin selection did not skip
  covenant-carrying UTXOs at the funder address. It would have picked one
  up with the wrong UTXO entry once the controls left GB coins there. Fixed
  before any submission (`funder::select`).

## Files

- **Added:**
  - `net/src/covtx.rs` (the `dnet cov` command);
  - `testnet/merge_tests.py`;
  - `testnet/race_test.py`;
  - this report;
  - `results/merge.log` and `results/race.log`;
  - `state/disposable-race-*`.
- **Changed:**
  - `net/src/funder.rs`: `build` with genesis groups; plain-only selection;
  - `net/src/main.rs`: the `cov` command;
  - `testnet/tn_wallet.py`: a `prefix` option for an independent seed, log
    and chain;
  - `testnet/run_testnet.py`: `Run(prefix)`;
  - `testnet/test_tn_wallet.py`: 3 new tests.
- **Preserved:** earlier results and signing records.

## Reproduce

```
cd lamport-test/design-d/net && cargo build --release
cd ../testnet
python -I -B test_tn_wallet.py
python -I -B merge_tests.py    # resumable; steps "merge/..." in state/chain.json
python -I -B race_test.py      # resumable; never resubmits the pair once "race/submitted" is recorded
```

A fresh run needs the existing `state/` folder: `merge_tests.py` uses the
lineage-2 live vault from it. It also needs a funded funder address.
