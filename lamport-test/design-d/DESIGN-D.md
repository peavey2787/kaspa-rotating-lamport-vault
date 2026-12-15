# Design D — lineage-anchored sweep (EXPERIMENTAL debugger prototype)

Status: prototype only. Not testnet-validated, not claimed secure. v5 and v3
are unchanged (artifact-manifest fingerprints still match).

## Files

| File | Role |
|---|---|
| `d-lineage-vault.part.sil` | D header, lineage rules, `spend` and `sweep` entries |
| `compose.py` | writes `d-lineage-vault.sil` = part + v5's digest and Lamport functions copied verbatim |
| `d-lineage-vault.sil` / `.json` / `.ctor.json` | composed source, compiled artifact (silverc), constructor args |
| `d_model.py` | oracle model: v5 test keys, template state substitution, digest (baseline oracle), covenant ids via `dvault covid` |
| `d_scenarios.py` | every transaction of the test matrix with per-input expectations |
| `run_d.py` | `build`, `check` (dvault), `measure` (dvault), `suite` (debugger), `reasons` (debugger failure lines) |
| `../measure/src/bin/dvault.rs` | whole-transaction checker on the official crates |
| `results/` | check, suite, reasons and measurement outputs |

## Rules as implemented

State: `root`, `lineage` (zero = unbound). `spend(signature, oppositeHashes, nextRoot)`:

- X1 `activeInputIndex == 0`.
- Input 0 carries no covenant → **S-A**: `lineage == 0`; output 0 carries an id that no input carries and no output continues (`OpCovInputCount == 0`, `OpCovOutputCount == 0`), which can only be a genesis binding whose id consensus recomputes.
- Input 0 carries C → **S-B** (`lineage == 0`, successor lineage := C) or **S-C** (`C == lineage`). Then:
  - X2: `OpCovInputCount(C) == 1`;
  - X3: `OpCovOutputCount(C) == 1` and `OpOutputCovenantId(0) == C`;
  - X4: `OpAuthOutputCount(0) == 1` and `OpAuthOutputIdx(0,0) == 0`.
- Successor rule:
  - 1–2 outputs; `nextRoot != root`;
  - X6: `validateOutputState(0, {nextRoot, lineage'})`;
  - X5: output 1 carries no covenant;
  - fee cap: outputs + MAX_FEE ≥ Σ all inputs (at most 16 inputs).
- The v5 digest and Lamport check follow, unchanged.

`sweep()` checks three rules:

- W1: `activeInputIndex != 0`.
- W2: `lineage != 0`.
- W3: `OpInputCovenantId(0) == lineage`.

### Deviations from the reviewed specification

1. **X4 is not applied in S-A.** `CovenantsContext::from_tx` records only continuations in `auth_outputs` and in the shared output list, so `OpAuthOutputCount(0)` is 0 for a genesis output.
   - S-A instead uses the stricter genesis-only check above. Case A31c shows it rejects adopting a foreign covenant.
   - Changing a genesis output's `authorizing_input` is rejected by consensus (A21b).
2. **S-A must create the genesis.** The specification said it "may"; here it is required (A31a).
3. **X4 decides no case.** X2 + X3 already imply X4, and every attempt to change `authorizing_input` is rejected by consensus first (A20, A20b). It is kept as specified, as defense in depth.

## Verification (executed)

| Check | Tool | Result |
|---|---|---|
| Covenant rules + every input's script, 135 matrix transactions | `dvault check` (official CovenantsContext::from_tx + TxScriptEngine, committed budgets) | 135/135 as expected |
| Same for 256 bit transactions | `dvault check` | 256/256 |
| Every D input of every transaction whose covenant rules pass | official debugger, `--run-all` | 383/383 |
| Bit coverage: 256 flipped-digest signatures (input 0) + the swept deposit | debugger | 512/512 (256 rejected at `reconstructedRoot == root`) |
| Rule attribution: each negative input re-run expecting success | debugger failure report | 80/80 rejected at the expected source line (`results/reasons.txt`) |
| Checker sanity: a wrong expectation | `dvault check` | reported as a mismatch, exit 1 |

Debugger vs consensus:

- The debugger aborts with an error when `from_tx` rejects a transaction. It cannot express an expected failure there, so the 7 covenant-rule rejections are verified only by dvault: A17, A18, A20, A20b, A21b, A31b, A35a.
- The debugger runs only the active input, so dvault is the whole-transaction check.
- Neither tool runs the consensus in-isolation rules, the UTXO set, or the mempool.

## Matrix (expected = observed in dvault and, where representable, in the debugger)

Input verdicts are listed in input order. "cov:" marks a rejection by the consensus covenant rules.

| Case | Verdict | Deciding rule (debugger line or consensus) |
|---|---|---|
| A1 rotation, A2 payment | accept | — |
| A3 one deposit; A4 three deposits, one generation | accept | — |
| A5 deposits from gen 2, 3, 4 and the live address, with payment | accept | — |
| A6 no live input | reject [pass, fail] | W3 |
| A6b deposit at input 0 signs with its own old key | reject [fail, fail] | `lineage == none`; W3 |
| A7 attacker lineage running the D template at input 0 | reject [pass, fail] | W3 |
| A8 live vault at index 1 | reject [fail, fail] | W1; X1 |
| A9 / A9b deposit spent via spend (old key / garbage) | reject | `lineage == none` |
| A10a–e successor: other root, foreign lineage, zero lineage, tampered template, plain address | reject | X6 |
| A11 two outputs carry C; A12 none | reject | X3 (`OpCovOutputCount`) |
| A13 C continued on output 1 | reject | X3 (`OpOutputCovenantId(0)`) |
| A14 merge: second C input | reject [fail, pass] | X2 |
| A15 / A15b merge a foreign lineage via sweep / via spend at index 1 | reject | W3 / X1 |
| A16 genesis covenant on the payment output | reject | X5 |
| A17 forged C by genesis; A18 C authorized by a non-C input | reject, cov: | WrongGenesisCovenantId |
| A19, A19b payment amount / script changed after signing | reject | Lamport |
| A20 `authorizing_input` 0→1 after signing; A20b out of range | reject, cov: | WrongGenesisCovenantId / AuthInputOutOfBounds |
| A21 genesis with 2 inputs | accept | — |
| A21b genesis `authorizing_input` 0→1 | reject, cov: | WrongGenesisCovenantId |
| A22a–e swept outpoint, amount, script, covenant id or sequence changed | reject | Lamport |
| A23a–c swept input added, removed or reordered | reject | Lamport |
| A24 previous generation's witness replayed; A24b that rotation in its own time | reject; accept | `nextRoot != root` |
| A25 live signature reused in another sweep | reject | Lamport |
| A26 wallet signs a second digest | refused | `dwallet/test_dwallet.py` (journal, determinism, reorganization, recovery) |
| A27a, A27b two conflicting sweeps of one live UTXO | each script-valid | one-time use is wallet-enforced; the double-spend needs a node |
| A28 double-spend of a swept deposit | NOT EXECUTED | UTXO set, needs a node |
| A29 fee cap + 1 across 7 inputs; A29b exactly at the cap | reject; accept | fee cap |
| A29c deposit value burned as fee (v5's active-input-only cap would accept) | reject | fee cap over all inputs |
| A30a, A30b S-B binds a foreign / zero lineage; A30c a bound generation changes lineage | reject | X6 |
| A31a S-A without genesis | reject | `started != none` |
| A31b S-A claims a wrong id | reject, cov: | WrongGenesisCovenantId |
| A31c S-A adopts a foreign continuation | reject | `OpCovInputCount(started) == 0` |
| A31d sweep in the genesis transaction | reject [pass, fail] | W3 |
| A32, A32b sweep a deposit at A1 / A0 (unbound) | reject | W2 |
| A33 sweep at index 0 | reject | W1 |
| A34 deposit carrying a foreign covenant | accept | the foreign covenant ends |
| A35a zero covenant id on output 0 | reject, cov: | WrongGenesisCovenantId |
| A35b live UTXO with a zero covenant id | reject [fail, fail] | `lineage == none`; W3 |
| A36a 3 outputs; A36b 17 inputs | reject | output count; MAX_INPUTS |
| A36c 16 inputs | script-valid | over the mass limit, see below |
| B1, B2, B3 bootstrap S-A → S-B → first S-C | accept | — |
| L1 old bound key spends a foreign-covenant deposit at its own address | reject | `cov == lineage` |
| L2 old bound key restarts a genesis from its own address | reject | `lineage == none` |
| L3, L4 late plain deposit at A0 / A1 spent by the already-used key 0 / 1 | **accept** (wallet must refuse) | S-A: unbound addresses stay spendable by their key |
| L5 foreign-covenant deposit at A1 bound by the already-used key 1 | **accept** (wallet must refuse) | S-B binds whatever covenant input 0 carries |
| L6 late deposit at A0 without key 0 | reject | Lamport |

The v5 suites, re-run against D:

- **Witness (5):** valid, altered secret, altered opposite hash, altered root, signature over another digest. As in v5.
- **Binding mutations (13 stale + 13 re-signed controls):** all stale cases rejected (Lamport).
  - Controls pass, except `active_input_index`, which now fails by design (X1/W1).
  - The version-0 control passes the scripts, but consensus rejects it in isolation (`CovenantBindingInV0`, `tx_validation_in_isolation.rs`). This is not executed here.
- **Successor (13):** v5's scenarios adapted to D. `reject_covenant_on_successor_output` became `reject_successor_without_covenant`.

## Measured costs (official MassCalculator, MAINNET_PARAMS; `results/measurements.md`)

| Transaction | Inputs | Size B | Compute | Transient (normalized) | Storage | Minimum fee (KAS) |
|---|---|---|---|---|---|---|
| Bootstrap S-A (genesis) | 1 | 45,365 | 59,135 | 90,730 | 1,520 | 0.09073 |
| Bootstrap S-B (bind) | 1 | 45,365 | 59,135 | 90,730 | 20 | 0.09073 |
| Rotation | 1 | 45,365 | 59,135 | 90,730 | 81 | 0.09073 |
| Payment | 1 | 45,418 | 59,558 | 90,836 | 6,128 | 0.09084 |
| Sweep 1 deposit | 2 | 74,126 | 88,396 | 148,252 | 0 | 0.14825 |
| Sweep 2 | 3 | 102,887 | 117,657 | 205,774 | 0 | 0.20577 |
| Sweep 4 | 5 | 160,409 | 176,279 | 320,818 | 0 | 0.32082 |
| **Sweep 7 (maximum)** | 8 | 246,692 | 264,162 | 493,384 (raw 986,768) | 0 | **0.49338** |
| Sweep 8 | 9 | 275,453 | 293,423 | 550,906 (raw 1,101,812) | 0 | 0.55091: over the block/mempool transient limit and over MAX_FEE |

- **Redeem script:** 28,699 B (v5: 28,074).
- **Each swept deposit** adds 28,761 B and 0.05752 KAS.
- **Initialization:** S-A + S-B = 0.18146 KAS of minimum fees, once.
- **Maximum sweep:** 7 deposits per transaction, measured. Both the 1,000,000 transient limit and the 0.5 KAS cap bind there. MAX_INPUTS = 16 is never the binding limit. The mempool uses the consensus block mass limits (`mining/src/mempool/config.rs`).

## Open assumptions and limits

- **Not yet run on a node:**
  - consensus in-isolation rules, the UTXO set and double spends;
  - mempool standardness. P2SH is a standard class; fixtures' bare `51` inputs are not, but they are test-only.
  - testnet-10 relay of covenant-bearing version-1 transactions and of chained unconfirmed ones;
  - testnet-10 mass parameters.
- **Not covered by the debugger:** consensus-level covenant rejections are verified by dvault, which calls the official function, not by the debugger.
- **Fixture outpoints are arbitrary**, so the bootstrap chain is not linked by real txids. Kaspa txids exclude signature scripts (A9 and A9b share a txid), so a successor outpoint is fixed by the signed body.
- **S-B trusts the wallet:** the wallet must confirm that the input's covenant is its own genesis id. On-chain, S-B only proves that some covenant carried by this UTXO is bound, under a one-time signature.
- **Unbound addresses:** A0 and A1 must never receive deposits (W2). Fund A0 once.
- **One-time use per key** is still wallet-enforced (A27).
- **Small deposits:** a deposit below about 0.0575 KAS costs more to sweep than it is worth.
