# Per-rotation fee study

Goal: lower the per-rotation fee of the Lamport vault without weakening
transaction binding, one-time key security or successor enforcement.

The baseline (`../lamport-message-merkle.sil`, 45 tests) is untouched and is
still validated by the root run-all scripts. Every variant here is composed by
`build_variants.py` from the baseline file itself:

- The transaction digest (`TX-DIGEST-FORMAT.md`) and the successor rules
  (`SUCCESSOR-RULES.md`) are copied byte for byte from the baseline source.
- A variant replaces only the Lamport verification section, written in
  `variants/<name>.part.sil`.

So no variant can diverge from the baseline in binding or successor code.

## Method (everything below was executed)

| Step | Tool |
|---|---|
| Compile | official `silverc` (silverscript-master) |
| Vectors | `study_oracle.py` reuses the baseline oracle's digest, fixtures, 13 mutations and 12 successor scenarios. `schemes.py` holds an independent Python twin of each signature scheme. |
| Security suite | official `silverscript-cli-debugger --run-all`: all 45 baseline cases (46 for W-OTS, which adds a seed-tamper case) |
| Fee, mass, units, wall-clock | `../measure` runs `kaspa-txscript 2.2.0` `TxScriptEngine` and `kaspa-consensus-core 2.1.0` `MassCalculator` with `MAINNET_PARAMS`. Wall-clock is the median of 15 full script validations of the vault input on this machine. |
| Opcode histogram | `../measure` `opstats`, which uses the official `kaspa_txscript::parse_script` |
| Shared-code identity | `run_study.py verify`: each variant's source starts with the baseline's digest and successor code verbatim, its entry calls `requireSuccessor(nextRoot)` and `txDigest()` before anything else and ends with the root check, it redefines no baseline function, and it carries the baseline's transaction-binding and successor cases with identical expectations |
| Bit coverage | `<variant>.bits.test.json`: 256 cases, one per digest bit. Each is a genuine signature over the digest with only that bit flipped, submitted with the original transaction. Run in the debugger for v5, v3 and r1. |
| Independent key-format check | `../measure` `v5ref`: a Rust implementation of `V5-KEY-FORMAT.md`, run against every v4/v5/v6 case |

To reproduce:

```
python3 -I -B run_study.py build     # compose, compile, generate vectors
python3 -I -B run_study.py verify    # shared code, case equivalence, Rust reference, KAT
python3 -I -B run_study.py suite     # official debugger: every vector + bit coverage
python3 -I -B run_study.py measure   # writes results/measurements.md
```

## Measured results

Both transactions come from the baseline oracle:

- **Rotation**: 1 vault input → 1 successor output.
- **Spend**: vault input plus a fee input → successor and payment outputs.

Column key:

| Column | Meaning |
|---|---|
| `size` | serialized size |
| `units`, `budget` | script units and committed compute budget |
| `compute` | `c_size` + `c_spk` + `c_budget`. The terms are recomputed from consensus parameters and checked against the official `MassCalculator` total. |
| `transient`, `transient_n` | raw / normalized to the compute scale (×0.5) |
| `storage` | contextual storage mass, which has no relay-fee floor |
| `limiting` | the larger of compute and normalized transient. This is the fee mass used by `mining/src/mempool/check_transaction_standard.rs`. |
| `feeKAS` | minimum relay fee at 100,000 sompi/kg |
| `ms` | median engine validation time |

| variant | case | redeem | sigscr | size | units | budget | compute | c_size | c_spk | c_budget | transient | transient_n | storage | limiting | feeKAS | ms |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| baseline | valid_rotation_one_input_one_output | 79120 | 95553 | 95754 | 23204719 | 2320 | 328124 | 95754 | 370 | 232000 | 383016 | 191508 | 10000 | compute | 0.32812 | 7.254 |
| baseline | valid_tx_bound_signature | 79120 | 95553 | 95861 | 23208319 | 2320 | 328601 | 95861 | 740 | 232000 | 383444 | 191722 | 0 | compute | 0.32860 | 7.489 |
| v1-chunked | valid_rotation_one_input_one_output | 38050 | 54481 | 54682 | 1471962 | 147 | 69752 | 54682 | 370 | 14700 | 218728 | 109364 | 10000 | transient | 0.10936 | 3.449 |
| v1-chunked | valid_tx_bound_signature | 38050 | 54481 | 54789 | 1475543 | 147 | 70229 | 54789 | 740 | 14700 | 219156 | 109578 | 0 | transient | 0.10958 | 3.722 |
| v2-chunked-split | valid_rotation_one_input_one_output | 62239 | 78670 | 78871 | 2306394 | 230 | 102241 | 78871 | 370 | 23000 | 315484 | 157742 | 10000 | transient | 0.15774 | 6.107 |
| v2-chunked-split | valid_tx_bound_signature | 62239 | 78670 | 78978 | 2309953 | 230 | 102718 | 78978 | 740 | 23000 | 315912 | 157956 | 0 | transient | 0.15796 | 5.532 |
| v3-chunked-divbit | valid_rotation_one_input_one_output | 35666 | 52097 | 52298 | 1457984 | 145 | 67168 | 52298 | 370 | 14500 | 209192 | 104596 | 10000 | transient | 0.10460 | 3.330 |
| v3-chunked-divbit | valid_tx_bound_signature | 35666 | 52097 | 52405 | 1461713 | 146 | 67745 | 52405 | 740 | 14600 | 209620 | 104810 | 0 | transient | 0.10481 | 3.411 |
| v4-lamport-hashlist | valid_rotation_one_input_one_output | 29050 | 45481 | 45682 | 1343924 | 134 | 59452 | 45682 | 370 | 13400 | 182728 | 91364 | 10000 | transient | 0.09136 | 2.813 |
| v4-lamport-hashlist | valid_tx_bound_signature | 29050 | 45481 | 45789 | 1347519 | 134 | 59929 | 45789 | 740 | 13400 | 183156 | 91578 | 0 | transient | 0.09158 | 2.910 |
| v5-lamport-hashlist-lean | valid_rotation_one_input_one_output | 28074 | 44505 | 44706 | 1337333 | 133 | 58376 | 44706 | 370 | 13300 | 178824 | 89412 | 10000 | transient | 0.08941 | 2.734 |
| v5-lamport-hashlist-lean | valid_tx_bound_signature | 28074 | 44505 | 44813 | 1340932 | 134 | 58953 | 44813 | 740 | 13400 | 179252 | 89626 | 0 | transient | 0.08963 | 2.504 |
| v6-lamport-hashlist-branchless | valid_rotation_one_input_one_output | 28330 | 44761 | 44962 | 1396594 | 139 | 59232 | 44962 | 370 | 13900 | 179848 | 89924 | 10000 | transient | 0.08992 | 2.861 |
| v6-lamport-hashlist-branchless | valid_tx_bound_signature | 28330 | 44761 | 45069 | 1400290 | 140 | 59809 | 45069 | 740 | 14000 | 180276 | 90138 | 0 | transient | 0.09014 | 2.650 |
| r1-lamport-128bit | valid_rotation_one_input_one_output | 15538 | 23777 | 23978 | 579840 | 57 | 30048 | 23978 | 370 | 5700 | 95912 | 47956 | 10000 | transient | 0.04796 | 1.377 |
| r1-lamport-128bit | valid_tx_bound_signature | 15538 | 23777 | 24085 | 583464 | 58 | 30625 | 24085 | 740 | 5800 | 96340 | 48170 | 0 | transient | 0.04817 | 1.793 |
| w1-winternitz16 | valid_rotation_one_input_one_output | 44339 | 46560 | 46761 | 682758 | 68 | 53931 | 46761 | 370 | 6800 | 187044 | 93522 | 10000 | transient | 0.09352 | 3.776 |
| w1-winternitz16 | valid_tx_bound_signature | 44339 | 46560 | 46868 | 719182 | 71 | 54708 | 46868 | 740 | 7100 | 187472 | 93736 | 0 | transient | 0.09374 | 3.805 |
| w2-winternitz4 | valid_rotation_one_input_one_output | 30320 | 34653 | 34854 | 1427248 | 142 | 49424 | 34854 | 370 | 14200 | 139416 | 69708 | 10000 | transient | 0.06971 | 2.733 |
| w2-winternitz4 | valid_tx_bound_signature | 30320 | 34653 | 34961 | 1440660 | 144 | 50101 | 34961 | 740 | 14400 | 139844 | 69922 | 0 | transient | 0.06992 | 2.657 |

Block share for a v5 rotation: compute 11.7%, transient 17.9%, storage 2.0%.
The binding resource is transient mass (bytes), not execution.

### Suite results

Official `silverscript-cli-debugger --run-all`, from the complete
`run-all-windows.cmd` run (exit 0, 61.8 min). Logs are in
`results/*.suite.txt`.

| Suite | Result |
|---|---|
| baseline (`lamport-message-merkle.test.json`) | 45 / 45 |
| v1, v2, v3, v4, v5, v6 | 45 / 45 each |
| r1 | 45 / 45 against its own oracle, which records that r1 *accepts* the forgery in `accept_forged_signature_over_other_digest` |
| w1, w2 | 46 / 46 each |
| v5 bit coverage | 256 / 256: every single-bit forgery rejected |
| v3 bit coverage | 256 / 256: every single-bit forgery rejected |
| r1 bit coverage | 256 / 256 as predicted: 128 rejected (bits 0–127), 128 forgeries **accepted** (bits 128–255) |

## Where the baseline's cost came from

The baseline's 23.2 M script units are almost entirely **copying**, not
hashing:

- The engine charges 1 unit per byte pushed onto the stack.
- Each SilverScript variable reference is compiled to a pick, i.e. a copy.
- So every unrolled iteration copied the 8 KB witness blobs and the growing
  16 KB leaf buffer.
- SHA-256 work is only about 41 K units (8 KB of secrets plus 511 × 64-byte
  node hashes, computed from the hash inputs).

Compute mass (2,320 budget × 100) was 71% of the fee-relevant mass.

The variants keep every buffer at or below 1 KB, which cuts script units by
about 94%. After that the fee-relevant mass is **transient mass** (2 grams
per serialized byte), so the fee is about **200 sompi per transaction byte**,
and only bytes matter:

| Part of a v5 rotation | Bytes | Fee share |
|---|---|---|
| Lamport witness (256 secrets + 256 opposite hashes) | 16,384 | 0.0328 KAS. Fixed for 256-bit Lamport with any commitment. |
| Redeem script: digest + successor code | ~2,960 | ~0.006 KAS |
| Redeem script: Lamport verification, unrolled 256× | ~25,100 (~98 B/bit) | ~0.050 KAS |
| Tx overhead, nextRoot, pushes | ~300 | — |

The ~2,960-byte figure was measured by compiling the shared code with the
Lamport check removed. That profiling-only file was then deleted, because it
was insecure.

The opcode histogram (`opstats`) shows that the remaining per-bit code is
mostly stack scheduling generated by the compiler. In v5, `OpPick`, `OpNip`,
`OpDrop`, `OpRot`, `OpDup`, `OpOver` and `OpRoll` account for about 11 KB, and
there is no source-level construct to avoid them.

## Variants and security assessment

### Same public key as the baseline (v1–v3): no cryptographic change

v1–v3 keep the same Lamport key pairs, the same witness format and the same
512-leaf Merkle tree. They produce the **identical root**
(`d8241853…`, equal to the baseline constructor argument). Only the
evaluation order changes: 16 chunks of 16 bits, so no 8–16 KB buffer is
copied per bit.

- **v1-chunked**: slice per bit, comparison-based bit extraction.
- **v2-chunked-split**: consumes the witness with `split()`. This is a
  measured *regression*: the compiler emits more stack shuffling.
- **v3-chunked-divbit**: v1 with arithmetic bit extraction. This is the
  cheapest option that keeps the baseline's exact key format.

### Changed commitment shape, same Lamport security (v4–v6)

v4–v6 use the same key pairs and the same witness: per bit, the revealed
secret plus the opposite public hash. The 512 public hashes are committed by
a two-level **hash list** instead of a Merkle tree:

- `chunkRoot_c = SHA256(32 ordered leaf hashes of bits 16c..16c+15)`, 1,024
  bytes each.
- `root = SHA256(chunkRoot_0..15)`, 512 bytes.

Security argument:

- **Commitment binding.** Changing any committed public hash while keeping
  the root requires a SHA-256 collision or second preimage, on fixed-length
  inputs. This is the same assumption the Merkle tree rests on.
- **No partial-opening gap.** A Merkle tree's advantage is short partial
  openings, which this vault never uses: every spend reveals all 512 hashes.
- **Unforgeability, transaction binding and one-time use are unchanged.**
  The verifier still places `SHA256(secret)` in the position selected by each
  digest bit, signs the full 256-bit digest, and runs the identical binding
  and successor code.

The only effect is a different root value: key generation must compute the
root with the hash-list rule. That is a format change, not a security change,
but it should be reviewed together with the wallet-side key generator.

- **v4-lamport-hashlist**: 16-bit running value.
- **v5-lamport-hashlist-lean**: per-byte bit extraction and one shared offset
  per bit. This is the **lowest-fee variant that keeps 256-bit Lamport
  security**.
- **v6-lamport-hashlist-branchless**: ordered pair taken as a slice of
  `sel‖opp‖sel`. Measured as slightly *larger* than v5; kept as a negative
  result.

### Reduced authenticated bits (r1): REJECTED

**r1-lamport-128bit** signs only the first 128 digest bits. It roughly halves
the fee, but forging then needs only a transaction whose digest agrees with a
signed one in those 128 bits:

- about 2^128 work classically;
- about **2^64 with Grover**, against at least 2^128 for the 256-bit baseline.

This weakens transaction binding and one-time-key security, so it violates
requirement 6.

Fewer bits also cannot be made safe by changing the digest: SHA-256's output
is what gets signed, and every bit dropped is a bit of second-preimage margin
lost.

Signing a smaller hash is the same as truncation, and was not built
separately. Winternitz (below) is the only way found to authenticate all 256
bits with fewer revealed values.

The bit-coverage suite shows this weakness directly. For r1, the 128 cases
that flip a bit in positions 128–255 are genuine forgeries, and the oracle
expects the contract to *accept* them. That the debugger does accept them
shows the suite detects unauthenticated bits.

r1 also fails one of the baseline's own 45 cases. The signature over a digest
that differs only in byte 31 is a genuine forgery under r1, which
authenticates only bytes 0–15, and the debugger accepts it. The oracle now
names that case `accept_forged_signature_over_other_digest`. `run_study.py
verify` requires r1 to deviate from the baseline cases in exactly this way,
and every other variant to match them.

### Winternitz (w1, w2): NEEDS CRYPTOGRAPHIC REVIEW — not adopted

Both variants sign the full 256-bit digest with a WOTS+-style scheme:

- **Checksum digits.** Lowering any message digit raises the checksum, so an
  attacker would need a SHA-256 preimage to forge.
- **Tweaked chain hash:** `F = SHA256(publicSeed ‖ (chain·w + step) as 2-byte
  LE ‖ x)`. This is the SPHINCS+ "simple" tweakable-hash form.
- **Public seed** is bound by `root = SHA256(publicSeed ‖ pk_0 ‖ … )`.

Parameters:

- **w1** (w=16): 67 chains, 2,144-byte witness. But 1,005 unrolled chain
  steps produce a 44 KB redeem script, so it is no cheaper than v5.
- **w2** (w=4): 133 chains of length 3, 4,256-byte witness, 30 KB script.
  It is the lowest-fee full-security candidate measured, at about 22% below
  v5.

Why they are not adopted:

- **Different security proof.** W-OTS security rests on the tweakable-hash
  (multi-target second-preimage / undetectability) proof in the random-oracle
  model, not Lamport's simple preimage argument. The bound is a few bits
  below 256-bit Lamport.
- **Unreviewed construction.** This is a new construction written in script
  by the same author as its oracle. The checksum encoding and digit order
  need independent review.
- **Worse key reuse.** Reuse is catastrophic, as with Lamport, but leaks
  more: signatures over two messages expose intermediate chain values. The
  vault's root rotation (`nextRoot != root`, successor enforced) still
  enforces one use per key, unchanged.

Adopting W-OTS is a cryptographic design decision for you, not a cost
optimization I can make unilaterally.

## v5 acceptance evidence

Each item below was established by the complete run-all run of this round.

1. **All 45 security cases pass.** v5 passed 45/45 in the official debugger:
   - 5 signature cases;
   - 13 transaction-mutation rejections, each with a re-signed control;
   - 14 successor and balance cases.

   `verify` checks that these are the baseline's cases, with identical
   expectations.
2. **All 256 bits are authenticated.** The bit-coverage suite passed 256/256
   on v5: a genuine signature over the digest with any single bit flipped is
   rejected.
   - The suite is shown to catch unchecked bits: on r1 the same suite
     confirms that 128 such forgeries are accepted.
   - Bits are also exercised across many digests: 14 valid cases (13
     re-signed controls plus the base) each sign a different transaction
     digest.
   - The witness lengths are fixed at 8,192 + 8,192 bytes. Nothing is
     shortened, and no parameter is reduced.
3. **The root construction is verified independently.**
   - `V5-KEY-FORMAT.md` specifies the construction.
   - The Rust reference `v5ref`, written from that specification, agrees
     with the Python oracle on all 557 v5 verdicts: the 45 cases, 256
     bit-coverage cases, and 256 checks of the bit-coverage witnesses against
     the digests they were made for.
   - It re-signs every one of the 284 valid witnesses byte for byte, and
     derives the contract's root `95472a7b…`.
   - The known-answer block in the specification is checked on every run.
   - The checks were confirmed to fail on a flipped verdict and on a
     corrupted valid witness.
4. **Transaction binding and successor rules are intact.** `verify` confirms
   that:
   - the v5 source contains the baseline's digest and successor code
     verbatim, including `MAX_FEE` (unchanged at 0.5 KAS);
   - the entry calls `requireSuccessor(nextRoot)` and `txDigest()` before
     anything else and ends with the root check;
   - no baseline function is redefined.

   The checks were confirmed to fail on an altered `MAX_FEE`, a removed
   successor call and a removed root check. All 26 mutation cases and 14
   successor cases pass.
5. **The fee is recalculated with the official engine and mass
   calculator.** Every component is reported. For a v5 rotation:

   | Component | Value |
   |---|---|
   | Size | 44,706 |
   | Compute mass | 58,376 = 44,706 size + 370 output SPK + 13,300 budget |
   | Transient mass (raw / normalized) | 178,824 / 89,412 |
   | Storage mass | 10,000 |
   | Limiting resource | transient |
   | Minimum relay fee | 8,941,200 sompi = **0.0894 KAS** |

   For the two-output spend it is 0.0896 KAS. The term-by-term compute
   recomputation must equal the `MassCalculator` total, or the tool fails.

Room left for optimization, from the table: the fee follows transient mass,
which is 2 grams per byte, so further savings must remove bytes.

- Lowering script units would not lower the fee until compute mass
  (58,376) exceeded normalized transient mass (89,412).
- Of the 44.7 KB, 16.4 KB is the irreducible 256-bit Lamport witness, about
  3 KB is the digest and successor code, and about 25 KB is the unrolled
  Lamport verification code.
- A v5 rotation uses 11.7% of a block's compute, 17.9% of its transient and
  2.0% of its storage capacity.

## Recommendation and decisions

1. **v5** (hash-list commitment) is the candidate. See the acceptance
   evidence above and the normative format in `V5-KEY-FORMAT.md`. The only
   functional change from the baseline is how the public-key root is
   computed.
2. **v3** is the fallback. It keeps the baseline's exact Merkle root and key
   format.
3. **w2** and **w1** (Winternitz) are measured only, and are not pursued. They
   are a different signature construction that would need its own
   cryptographic review.
4. **r1** is rejected.

## Limits of this study

- **Engine only.** Fees use the rusty-kaspa 2.1.0 mempool default relay rate
  and the 2.1.0/2.2.0 crate mass rules, not live-network observation.
  Whether the opcodes and covenant features used are active on mainnet is
  still unverified, as in COST-MEASUREMENTS.md.
- **Wall-clock depends on the machine.** It is the in-process engine
  validation time on this machine (median of 15). It excludes the debugger,
  which spends seconds per test on compilation and session setup.
- **`MAX_FEE` is unchanged** (0.5 KAS) in every variant, by decision. Fee
  policy is a separate change, made after the new contract is validated.
- **Independence is limited.** The Rust reference, the Python oracle and the
  contract were all written by the same author (Claude). The Rust reference
  was written from `V5-KEY-FORMAT.md` rather than ported from the oracle, and
  the three agree on every case. That rules out a mistake made in only one
  of them, but not a shared misreading of the specification. A review of
  `V5-KEY-FORMAT.md` by someone else is the remaining independence step.
