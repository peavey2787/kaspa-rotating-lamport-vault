# Kaspa mainnet compatibility of the v5 vault

Scope: `fee-study/v5-lamport-hashlist-lean.sil`, the candidate contract, and
its compiled artifact `fee-study/v5-lamport-hashlist-lean.json`. The v3
fallback uses the same opcode set apart from its Merkle verifier, and the same
rules below apply to it.

This document separates three kinds of claim:

* **VERIFIED (code)**: read in the official rusty-kaspa source at the mainnet
  release tag.
* **VERIFIED (exec)**: enforced while the official engine ran our transactions
  (debugger suites and `measure`).
* **VERIFIED (live)**: observed on mainnet through the public REST API
  `api.kaspa.org` on 2026-12-13. Only public chain state was requested.
* **ASSUMPTION**: not established by any of the above.

## 1. Which code is "mainnet"

| Claim | Status | Evidence |
|---|---|---|
| The mainnet release is rusty-kaspa **v2.1.0** (published 2026-09-22). | VERIFIED (live) | GitHub releases API; `api.kaspa.org/info/kaspad` reports `serverVersion 2.1.0`, `isSynced true`. |
| The Toccata hardfork (KIP-16/17/20/21: covenants, v1 transactions, compute budgets) activated on mainnet at DAA score 474,165,565. | VERIFIED (code + live) | `toccata_activation: ForkActivation::new(474_165_565)` in `MAINNET_PARAMS`, `consensus/core/src/config/params.rs` at tag v2.0.1. The live virtual DAA score was 617,568,746, past activation. v2.1.0 removes the fork switch and makes Toccata rules unconditional. |
| Mainnet blocks carry version-1 transactions with per-input compute budgets. | VERIFIED (live) | The sampled tip block (header version 2, DAA 617,568,740) contains `version: 1` transactions with a compute-budget input field. |
| The crates we execute against are the mainnet code. | VERIFIED (code) | See the next paragraph. |

**What the crates match.** The debugger (`silverscript-master/Cargo.lock`) and
`measure` (`measure/Cargo.lock`) both link the crates.io packages
kaspa-txscript 2.2.0 and kaspa-consensus-core 2.1.0. Byte-for-byte comparison
against tag v2.1.0, line endings normalised:

* **Identical:** consensus-core `config/params.rs`, `config/constants.rs`,
  `constants.rs`, `mass/mod.rs`, `mass/units.rs` and `tx.rs`; txscript
  `opcodes/mod.rs`, `runtime_resource_meter.rs` and `covenants.rs`.
* **One difference:** txscript `lib.rs` differs from the tag by a single
  re-export line (`risc0_circuit_recursion` in the `zk_deps` module). It has no
  execution effect.

The consensus files below were also identical between the local
`rusty-kaspa-master` checkout and the tag:

* `tx_validation_in_isolation.rs`, `tx_validation_in_utxo_context.rs`;
* mempool `check_transaction_standard.rs`, `check_transaction_limits.rs`,
  `config.rs`.

The remaining master-vs-tag differences are refactors: no_std imports, doc
comments, a deprecation note on the ZK-precompile opcodes, and secp error
mapping. None of them changes a constant or rule used here.

## 2. Opcodes

These are all 79 distinct opcodes in the v5 redeem script (28,074 bytes):

* 57 named opcodes;
* 17 small-integer constants;
* 5 data pushes.

They were parsed with the official `kaspa_txscript::parse_script` and are
grouped by role, with the count in the script in brackets. Reproduce the list
with `measure/target/release/opstats fee-study/v5-lamport-hashlist-lean.json`.

* **Stack and flow:** OpPick (4806), OpNip (2945), OpDrop, OpDup, OpRot, OpOver,
  OpRoll, OpSwap, Op2Swap, OpToAltStack, OpFromAltStack, OpIf/OpElse/OpEndIf,
  OpVerify, OpReturn (1: the compiler's entry-dispatch `OpElse OpReturn` for an unknown entry selector, the last 3 bytes of the script).
* **Constants:** OpFalse, OpTrue, Op2…Op16.
* **Data pushes:** OpData1, OpData2, OpData4, OpData30 (the digest domain tag),
  OpData32 (hashes, roots, the state field).
* **Arithmetic and comparison:** OpAdd, OpSub, OpMul, OpDiv, OpMod, OpNot,
  OpBoolAnd, OpNumEqual, OpNumEqualVerify, OpLessThan, OpLessThanOrEqual,
  OpGreaterThan, OpGreaterThanOrEqual, OpEqual, OpEqualVerify.
* **Byte strings:** OpCat (1008), OpSubstr (593), OpSize, OpNum2Bin (87).
* **Hashing:** OpSHA256 (274), OpBlake2b (1, the successor P2SH hash).
* **Transaction introspection:** OpTxVersion, OpTxInputCount, OpTxOutputCount,
  OpTxLockTime, OpTxSubnetId, OpTxGas, OpTxPayloadLen, OpTxPayloadSubstr,
  OpTxInputIndex, OpOutpointTxId, OpOutpointIndex, OpTxInputSeq,
  OpTxInputAmount, OpTxInputSpk, OpTxInputScriptSigLen,
  OpTxInputScriptSigSubstr, OpTxOutputAmount, OpTxOutputSpk.
* **Covenant IDs:** OpInputCovenantId (16), OpOutputCovenantId (18).

What the source and the suites establish about these opcodes:

* **Status in the engine (VERIFIED, code).** None of them is in the engine's
  disabled set, which is OpLeft, OpRight, Op2Mul, Op2Div, OpLShift and
  OpRShift. None is in the reserved set (OpReserved*, OpVer*). None is one of
  the deprecated ZK-precompile opcodes.
* **No version gating (VERIFIED, code).** The engine has no per-version
  opcode switch: `EngineFlags` carries only `sigop_script_units`. Every opcode
  above is therefore available to any transaction that consensus accepts.
* **Exercised by the suites (VERIFIED, exec).** Every valid case in the v5
  suites executes these opcodes in the official engine (45/45, plus 256/256
  bit cases).
* **OpReturn (VERIFIED, exec).** OpReturn sits in the unknown-entry branch, which only paths that must
  fail can reach. No valid case reaches it.
* **Signature operations (VERIFIED, code + exec).** The script has no
  OpCheckSig family opcode. The P2SH sig-op count is therefore 0, within the
  standardness limit `MAX_STANDARD_P2SH_SIG_OPS = 15`.

## 3. Covenant feature use

| Rule | Status |
|---|---|
| The contract never creates or continues a covenant binding: `requireNoCovenant` checks that every output's `OpOutputCovenantId` is 32 zero bytes. Input covenant IDs are read only as part of the transaction digest. | VERIFIED (code: `.sil`; exec: cases `reject_covenant_on_successor_output`, `reject_covenant_on_payment_output`) |
| Consensus validates covenant bindings (`CovenantsContext::from_tx`) before scripts run. A transaction with no bindings passes this check trivially. Version-0 transactions may not carry bindings (`CovenantBindingInV0`). | VERIFIED (code: `tx_validation_in_utxo_context.rs`, `tx_validation_in_isolation.rs`) |
| `measure` builds the same `CovenantsContext` and runs `TxScriptEngine::from_transaction_input_with_script_units_limit` with `EngineFlags::default()` (`sigop_script_units = 1000` grams, equal to mainnet `mass_per_sig_op`). This is the same call consensus `check_scripts_sequential` makes. | VERIFIED (code) |
| The successor is a P2SH output: blake2b over the re-instantiated redeem script, through `validateOutputState`. A P2SH output is a standard script class. | VERIFIED (code + exec) |

## 4. Script and transaction limits

| Limit (mainnet value) | Source | v5 value | Status |
|---|---|---|---|
| Script size ≤ 1,000,000 bytes (`MAX_SCRIPTS_SIZE`) | txscript `lib.rs` | redeem 28,074 | VERIFIED (code + exec) |
| Element size ≤ 1,000,000 bytes (`MAX_SCRIPT_ELEMENT_SIZE`) | txscript `data_stack.rs` | largest push 28,074 (redeem); witness elements 8,192 | VERIFIED (code + exec) |
| Stack depth ≤ 244 (`MAX_STACK_SIZE`, main + alt) | txscript `lib.rs` | enforced on every opcode; all valid cases complete | VERIFIED (exec); peak depth not separately recorded |
| Operations ≤ 1,000,000 non-push opcodes (`MAX_OPS_PER_SCRIPT`) | txscript `lib.rs` | 28,074 bytes bound the opcode count from above | VERIFIED (code) |
| Signature script ≤ 250,000 bytes (`MAX_SIGNATURE_SCRIPT_LEN`) | consensus-core `params.rs` | 44,505 | VERIFIED (code) |
| Script public key ≤ 10,000 bytes | `params.rs` | 35 (P2SH) | VERIFIED (code) |
| Inputs and outputs ≤ 1,000 each | `params.rs` | contract caps 16 inputs and 2 outputs | VERIFIED (code) |
| Transaction version ≤ 1 (`TX_VERSION_TOCCATA`) | `tx_validation_in_isolation.rs` | 1 | VERIFIED (code) |
| Compute budget fits the u16 input field | consensus-core `tx.rs` | 133 (rotation), 134 (spend) | VERIFIED (code + exec: `measure` derives it with `ComputeBudget::checked_covering_script_units`) |
| Script units ≤ budget × 10,000 + 9,999 free units per input | `mass/units.rs` | 1,337,333 ≤ 1,339,999 | VERIFIED (exec: the engine runs under exactly this limit) |

## 5. Mass and fee rules

| Rule | Status |
|---|---|
| Compute mass = serialized size × 1 + Σ output (2 + SPK) × 10 + Σ compute budget × 100. `measure` recomputes these three terms from `MAINNET_PARAMS` and refuses to report if they differ from `MassCalculator`. | VERIFIED (code + exec) |
| Transient mass = size × 4. Its normalized value uses cofactors from the block limits {compute 500,000, storage 500,000, transient 1,000,000}. | VERIFIED (code + exec) |
| Mempool minimum fee = max(compute, normalized transient) × 100,000 / 1000 sompi, that is 100 sompi per gram (`DEFAULT_MINIMUM_RELAY_TRANSACTION_FEE`). Storage mass has no relay-fee floor. | VERIFIED (code: `check_transaction_standard.rs`). The live fee estimate returned `feerate 100` for every bucket (VERIFIED live). |
| Mempool rejects a transaction whose compute, transient or storage mass exceeds the block limit. | VERIFIED (code: `check_transaction_limits.rs`). v5 rotation: compute 58,376 (11.7 %), transient 178,824 (17.9 %), storage 10,000 (2.0 %). |
| The storage mass commitment in the transaction must equal the computed contextual storage mass (`WrongMass`). | VERIFIED (code). The contract does not read this field. It is uniquely determined by the transaction, so it adds no signing degree of freedom. The wallet must set it. |
| Storage mass (KIP-9) grows roughly as 10¹² / output value in sompi. A single output must therefore be worth about 0.02 KAS or more to stay under the 500,000 block limit. | VERIFIED (code: `STORAGE_MASS_PARAMETER`). The wallet's payment policy enforces this through the official contextual mass calculator. |
| The mempool supports RBF. | VERIFIED (code: `get_orphan_transaction_rbf_policy`). A Lamport wallet must **never** fee-bump by re-signing, because that is key reuse. A stuck transaction is bumped with CPFP from the successor instead. |

## 6. Assumptions (not established here)

1. **No live broadcast.** No v5 transaction has been broadcast to mainnet or
   to Testnet-10. Acceptance was established with the official engine and mass
   code, not by a running node's full pipeline. Not exercised:
   * P2P relay;
   * block-template selection;
   * mempool eviction under load;
   * the orphan pool.
2. **Fee floor and congestion.** The minimum relay fee is a node *policy*.
   Nodes may raise it, and inclusion under congestion needs a feerate above
   100 sompi/gram. The 0.5 KAS `MAX_FEE` gives about 5.6× headroom over the
   v5 minimum.
3. **Consensus checks not run on our fixtures.** These were read in the
   source, not executed:
   * UTXO existence;
   * coinbase maturity;
   * sequence-lock and lock-time context;
   * the mass-commitment equality.
4. **Future hardforks.** A future fork could reprice opcodes or mass, which
   would change the fee. It cannot invalidate an existing UTXO's spending path
   unless opcodes are removed. That is a general P2SH risk, not specific to
   v5.
5. **Compiler.** The SilverScript compiler is pre-1.0 (`pragma ^0.1.0`). The
   artifact is pinned by hash in `fee-study/results/artifact-manifest.json`.
   The suite step writes that file, and measure and the wallet check it, so
   a compiler change cannot silently alter the deployed script.
