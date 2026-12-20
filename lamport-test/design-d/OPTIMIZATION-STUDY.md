# Design D cost study: Lamport kept, everything else questioned

Goal: find where Design D's 45 KB transaction goes, and which parts are
intrinsic to 256-bit Lamport and which come from our implementation. Lamport,
its key format (V5-KEY-FORMAT.md) and the vault contract are unchanged. The
current contract stays the reference; every alternative below is checked
against it.

Measured with the official tools: `silverc`, the `silverscript-cli-debugger`,
`kaspa-txscript` 2.2.0 `TxScriptEngine` and the `kaspa-consensus-core` 2.1.0
`MassCalculator` (MAINNET_PARAMS). Every number is reproduced by the root
`run-all` scripts unless it is marked as an estimate.

## 1. Where a payment's 45,418 bytes go

| Part | Bytes | Intrinsic? |
|---|--:|---|
| Lamport witness: 256 secrets + 256 opposite hashes | 16,384 | **Yes.** One 32-byte secret per digest bit, plus the 256 hashes needed to rebuild a 32-byte public-key commitment. |
| Redeem script: Lamport verifier, as compiled | ~25,092 | **Mostly no.** See section 2. |
| Redeem script: digest, lineage and successor rules | ~3,607 | Partly. Not profiled further. |
| Transaction fields, pushes, outputs | ~335 | Yes. |

The verifier and the digest/lineage figures come from compiling the contract
with the Lamport section removed: 2,982 B for v5's shared code. That build was
profiling-only and insecure, so it was never kept. D's lineage rules add 625 B
(28,699 − 28,074).

The fee is set by transient mass, which is 2 grams per serialized byte. So
the fee is about 200 sompi per byte, and only bytes matter. Executed work
(compute mass) is not the binding limit.

## 2. The verifier: 99 bytes per bit, of which about 1 is hashing

The opcode histogram of one compiled 16-bit chunk (`opstats`, official
`parse_script`), per digest bit:

| Opcodes | Bytes per bit |
|---|--:|
| `OpPick` 17.8, `OpNip` 11.5, `OpDrop` 4.4, `OpDup` 3.3, `OpOver` 2.3, `OpRoll` 2.1, `OpRot` 2.0 (stack moves) | ~43 |
| Small-integer and data pushes (loop offsets, constants) | ~30 |
| `OpMul` 3.5, `OpAdd` 2.4, `OpDiv`, `OpMod` (offsets recomputed at run time) | ~8 |
| `OpCat` 3.2, `OpSubstr` 2.4, `OpIf`/`OpElse`/`OpEndIf` | ~8 |
| **`OpSHA256`** | **~1.1** |

SilverScript unrolls the loop but does not fold the constant offsets, and it
copies every variable it reads. Source-level rewrites moved the result only a
little:

| Rewrite (one chunk, same semantics) | Chunk bytes | Change |
|---|--:|--:|
| v5 as shipped | 1,587 | — |
| running offset instead of `(k*8+b)*32` | 1,706 | worse |
| inlined pair, ternary on `v < 128` | 1,482 | −6.6 B/bit |
| consume the chunk from the front | 1,689 | worse |
| interleaved witness `s ‖ P` per bit (whole contract) | +1,990 | worse |

The compiler has no optimizer switch or inline-assembly form, so the source
language alone cannot reach the floor.

### Hand-assembled floor (`measure/src/bin/rawlamport.rs`)

The same verification, written with the official `ScriptBuilder` and run in
the official `TxScriptEngine`:

| | Compiled v5 | Hand-assembled |
|---|--:|--:|
| Lamport verifier | ~25,092 B (99 B/bit) | **10,168 B (39.7 B/bit)** |
| Witness pushes | 16,390 B | 16,640 B (+250) |

- Every verdict agrees with the specification reference (`v5key`, written
  from V5-KEY-FORMAT.md): 391 cases. They cover the valid signature, all 256
  single-bit forgeries, tampered secrets and opposite hashes, items one byte
  short or long, and 64 random messages, each valid and with a wrong message.
- It is part of `run-all`.
- The root, key and accept set are unchanged. Each witness item is checked to
  be exactly 128 bytes, so no byte can move between words.
- **Consensus limit found:** the engine allows at most 244 stack items. The
  witness therefore cannot be 512 separate words. It is 128 items of two bits
  each, and slicing the words out costs about 16 of the 39.7 bytes per bit.

The floor covers the Lamport check only, with the message pushed by the
witness. It is not a vault: the digest and lineage rules would also have to be
hand-assembled or spliced in, and no such contract exists.

**Estimate, not measured:** D's payment with this verifier would be about
30.7 KB, against 45.4 KB, and its minimum fee about 0.061 KAS, against 0.091.

## 3. Sweeping deposits: the inbox address (`d-inbox.sil`)

Today every deposit sits at an old vault address, so its sweep input carries
the whole 28.7 KB vault script. That is why a sweep stops at 7 deposits.

`d-inbox.sil` is a separate 123-byte P2SH script bound to the lineage id C.
It is spent only at an input index other than 0, with input 0 carrying C.

- **The vault contract is unchanged.** Input 0 carrying C is the live vault:
  consensus and the contract allow exactly one continuation, always into the
  vault script. That vault runs `spend`, so its one-time Lamport signature
  covers every input and output, and its fee cap covers the sum of all inputs.
- The vault key stays the sole authority, the vault pays the fee, and no
  Schnorr key is involved.
- The address is fixed for the life of the lineage, across every rotation.

| Sweep | Old addresses | Inbox address |
|---|--:|--:|
| 1 deposit | 74,126 B · 0.148 KAS | 45,549 B · 0.091 KAS |
| 7 deposits | 246,692 B · 0.493 KAS | 46,653 B · 0.093 KAS |
| 15 deposits | 476,780 B: over the block limit and the fee cap | 48,125 B · 0.096 KAS |

Each inbox deposit adds about 184 B, against 28,761 B. MAX_INPUTS (16) now
binds instead of mass.

Cases I1–I10 are checked by dvault (the whole transaction in the official
engine) and by the debugger on every inbox input:

| Case | Expected = observed |
|---|---|
| I1 one inbox deposit; I2 two deposits at the same address; I3 inbox plus an old-address deposit, with a payment | accept |
| I4 no vault at input 0 (an ordinary input there) | inbox rejects |
| I5 the attacker's own D vault, with another lineage, at input 0 | inbox rejects |
| I6 an old bound key at input 0 claims the deposit | both reject |
| I7 inbox at index 0, vault at 1 | both reject |
| I8 inbox input added after the vault signed | vault rejects (Lamport) |
| I9 the deposit's value burned as fee | vault rejects (fee cap) |
| I10 an inbox built for lineage zero | inbox rejects |

Inbox trade-offs and assumptions:

- **Every sweep is a signed vault spend,** so it uses one Lamport generation.
  A sweep can be combined with a payment. Unlike OTS Chain's inbox, nobody
  else can sweep: that is the requirement, not a gap.
- **The inbox lives only as long as the lineage.** The contract always keeps
  a successor at output 0, so the lineage cannot end through the vault. But
  an owner who loses the keys strands the inbox too.
- **C must be authentic.** The wallet derives the inbox address from its own
  genesis. An address built from a wrong C gives the funds to whoever controls
  that C.
- **Not run on a node:** these are local checks. The node's standardness
  policy for this P2SH input has not been checked.

## 4. Intrinsic versus implementation

| Cost | Size | Verdict |
|---|--:|---|
| Lamport witness | 16,384 B per vault spend | Intrinsic to 256-bit Lamport with a 32-byte public-key commitment |
| Verifier code | 25.1 KB compiled; ≤ 10.2 KB possible | **At least 14.9 KB is compiler artifact** |
| Per-deposit sweep cost | 28,761 B | **Architectural artifact:** 184 B with the inbox |
| Digest and lineage code | 3.6 KB | Not studied. Probably partly artifact. |

Even at the floor, a Lamport spend carries 16.4 KB of witness. That is more
than OTS Chain's whole 9.0 KB payment. With Lamport kept, D's payment cannot
match OTS Chain's. Sweeps can match and beat it, because D sweeps many
deposits under one signature.

## 5. Winternitz (reviewed, not integrated)

The fee study already holds two WOTS+-style prototypes in our toolchain
(`fee-study/variants/w1-winternitz16`, `w2-winternitz4`). They are not part
of D. Measured on v5's shapes:

- w=16: 46,761 B;
- w=4: 34,854 B;
- v5 Lamport: 44,706 B.

In our compiler, Winternitz was not smaller: the chain code is unrolled and
bloated like the Lamport code. OTS Chain's small size comes mainly from its
different compiler (Argent) and grouping, plus a 2 KB signature.

| | Standard WOTS / WOTS+ / LM-OTS | OTS Chain's constant-sum (KOC1) |
|---|---|---|
| Specification | WOTS+ in XMSS (RFC 8391) and SLH-DSA (FIPS 205); LM-OTS in RFC 8554 / NIST SP 800-208 | Their own; constant-sum family (WOTS+C, SPHINCS+C, Kudinov et al. 2022) |
| Message encoding | Base-w digits plus a checksum | Salt-ground digest whose 64 digits sum to 480; no checksum |
| Chain hashing | Tweaked or keyed per chain and step (WOTS+ masks, LM-OTS identifiers) | Plain BLAKE3, the same function at every position |
| Review | Years of public analysis; standardized | Proof written by AI models; human review pending, as their docs state |
| Multi-target | Tweaks bound multi-key and multi-chain attacks | Their docs state multi-key security is not established |
| Signer | Deterministic | Salt grinding, about 93 trials on average; variable time |
| Verifier subtlety | Checksum computation | Nibble-sum arithmetic modulo 255 in script |

Failure modes common to every one-time scheme, Lamport included:

- a second signature under the same key breaks it;
- the wallet's single-use rule is the real guarantee;
- off-chain signing, such as proofs of reserves, counts as a use.

Before any Winternitz variant were considered:

- use a standardized parameterization (LM-OTS or WOTS+ with tweaks), not an
  untweaked constant-sum chain;
- implement it in the official toolchain and measure it;
- get it independently reviewed.

An AI-written reduction, OTS Chain's or ours, is not that review.

## Unresolved assumptions

- **A hand-assembled verifier inside the vault is not built.** It needs
  either compiler improvements (constant folding, stack scheduling) or a
  spliced raw section. The splice adds an unreviewed code path, which works
  against D's transparency goal.
- **The 30.7 KB payment figure is an estimate.**
- **The inbox has not run on testnet,** and the node's P2SH standardness for
  it is not checked.
- **The digest and lineage code (3.6 KB) was not profiled.**
