# v5 Lamport key format: hash-list commitment, version 1

This is the normative description of the key, signature and public-key root
used by `v5-lamport-hashlist-lean.sil` (and the identical v4/v6 contracts),
and of the wallet's key derivation. It is written for independent
cryptographic review. An implementation that follows it can generate
compatible vault keys, sign, and check commitments without reading the
contract or the oracles.

Four implementations exist, and every validation run checks them against
each other:

| Implementation | Location |
|---|---|
| The contract (on-chain verifier) | `variants/v5-lamport-hashlist-lean.part.sil` |
| Python oracle (signer, verifier) | `schemes.py` class `Lamport` with `commitment="hashlist"`, `lamport_leaves` |
| Python wallet (seed derivation, signer) | `../wallet/v5_keys.py`, on top of the oracle's root and signer |
| Rust reference (derivation, key generation, signer, verifier), written from this document | `../measure/src/bin/v5ref.rs` |

Notation:

- `SHA256` is FIPS 180-4 SHA-256 with a 32-byte output.
- `HMAC-SHA256(K, m)` is RFC 2104 HMAC with SHA-256 (64-byte block).
- `||` is byte concatenation.
- `u16be`, `u32be` are unsigned big-endian integers of 2 and 4 bytes; `u8` is one byte.
- `X[a .. b]` is bytes `a` (inclusive) to `b` (exclusive).
- Indices are zero-based.

Review checklist. Each item is settled in the section named:

| Question | Section |
|---|---|
| What exactly is signed, and who computes it | 1 |
| Bit ordering | 1 |
| Secret-key requirements, wallet derivation, test derivation | 2 |
| Public key and root construction | 3, 4 |
| Witness byte layout and on-chain encoding | 5 |
| Exact verification procedure, in contract order | 6 |
| Security assumptions, domain separation, one-time use, multi-target loss | 7 |
| Known-answer values | 8 |

## 1. Message

The signed message `M` is the 32-byte transaction digest of
`../TX-DIGEST-FORMAT.md` (format v1), unchanged from the baseline:

```
M = SHA256( "KaspaLamportVault/tx-digest/v1" || encoded transaction fields )
```

The 30-byte ASCII domain tag comes first. The fields are every
transaction-level, input and output field that transaction introspection
exposes: version, lock time, subnetwork, gas, payload, active input index,
and every input's outpoint, sequence, amount, script public key and covenant
id. They also include every output's value, script public key and covenant
id. The exclusions are listed in TX-DIGEST-FORMAT.md: signature scripts,
compute commits / sig-op counts, UTXO DAA score, the coinbase flag and the
mass commitment.

The contract computes `M` itself from transaction introspection on every
spend. The spender never supplies `M`, so a witness can only verify against
the digest of the transaction that carries it.

**Bit order.** Bit `i` (0 ≤ i < 256) is

```
m_i = (M[floor(i / 8)] >> (7 - (i mod 8))) & 1
```

Within each byte the most significant bit comes first, and bytes are taken
in order. All 256 bits are signed. The contract extracts the same bits
bytewise: for each byte `v`, bit = `v / 128`, then `v = (v mod 128) * 2`,
eight times. The 256-case bit-coverage suite checks this position by
position (see §7.4).

## 2. Secret key

The secret key of one generation is 256 pairs of 32-byte values `s[i][b]`,
with 0 ≤ i < 256 and b ∈ {0, 1}: 512 values, 16,384 bytes in total.

### 2.1 Requirements (any key generator)

- Every `s[i][b]` must be computationally indistinguishable from 32
  independent uniform random bytes to anyone without the master secret.
- No value may be shared between two keys, two generations, two accounts or
  two wallets.
- Each generation's key signs **exactly one** digest. A second signature,
  even one never broadcast, is key reuse (§7.5).

The vault enforces on chain only that the next generation uses a different
root (`nextRoot != root`). It cannot see whether a wallet signed twice. The
wallet's signing log enforces one digest per generation (`../wallet/WALLET.md`).

### 2.2 Wallet derivation (normative for funds)

```
seed            master recovery seed, ≥ 32 bytes, from a CSPRNG (≥ 256 bits of entropy)
label           "KaspaLamportVault/v5/secret"                          (27 ASCII bytes)
s[a][g][i][b] = HMAC-SHA256( seed, label || u32be(a) || u32be(g) || u16be(i) || u8(b) )
```

- `a` is the account and `g` the generation, both 0 ≤ … < 2^32.
- `i` is the bit, 0 ≤ i < 256, and `b` ∈ {0, 1} is the raw byte 0x00 or 0x01.
- The HMAC message always has the same length: 27 + 4 + 4 + 2 + 1 = 38 bytes.
  Because every field has a fixed width, no two tuples `(a, g, i, b)` encode
  to the same message.
- The seed is the HMAC key. Per RFC 2104, a seed longer than 64 bytes is
  first replaced by its SHA-256.
- Generation `g + 1` of account `a` is the successor key of generation `g`.
  A wallet funds generation 0 and derives every later generation as it
  rotates.
- The seed must be dedicated to this derivation. If it is derived from a
  wider master secret (for example a mnemonic), that derivation must use its
  own distinct label, so that no other protocol ever computes HMAC with this
  key.

Seed encoding (mnemonic words, storage, encryption at rest) is outside this
format.

### 2.3 Test-vector derivation (disposable test keys only, never for funds)

```
s[i][b] = SHA256(seed || "/bit/" || u16_be(i) || "/branch/" || ascii(b))
seed      = "silverscript-lamport-dynamic-message-test-v1"
next seed = seed || "/generation/1"
```

Here `ascii(b)` is the single byte `"0"` or `"1"`. This derivation is public,
so these keys must never protect funds. The study's contract test vectors and
the §8.1 values use it.

## 3. Public key

`P[i][b] = SHA256(s[i][b])`: 512 public hashes, each over a 32-byte input.

## 4. Root (the vault's `publicKeyRoot` / state `root`)

```
chunk c (0 ≤ c < 16) covers bits i = 16c .. 16c + 15
chunkRoot[c] = SHA256( P[16c][0] || P[16c][1] || P[16c+1][0] || P[16c+1][1] || ... || P[16c+15][0] || P[16c+15][1] )   (1,024-byte input)
root         = SHA256( chunkRoot[0] || chunkRoot[1] || ... || chunkRoot[15] )                                         (512-byte input)
```

The leaf order is `(i, b)`: for each bit, branch 0 then branch 1. It is not
in message order: the message selects which of the pair is revealed, but the
pair's position in the chunk is fixed. Every input has a fixed length, with
no length prefix and no domain tag (§7.3 explains why that is safe).

This root is **not** the baseline's 512-leaf Merkle root: the same secret
key gives a different root under v1–v3 and under the baseline.

The vault's redeem script for a generation is the pinned compiled template
with `root` in its single state field. The state span is one 33-byte push,
`0x20 || root`, at the offset recorded in the artifact. See
`../wallet/vault_contract.py` and `results/artifact-manifest.json`.

## 5. Witness

For message `M`, the entry `spend(signature, oppositeHashes, nextRoot)`
receives:

```
signature      = s[0][m_0]     || s[1][m_1]     || ... || s[255][m_255]       (8,192 bytes)
oppositeHashes = P[0][1 - m_0] || P[1][1 - m_1] || ... || P[255][1 - m_255]   (8,192 bytes)
nextRoot       = root of the next generation's key (section 4)                (32 bytes)
```

**On-chain encoding.** The SilverScript ABI
(`silverscript-abi` `encode_entry_sig_script`) builds the input's signature
script from canonical data pushes, in this order:

| Push | Bytes | Opcode used |
|---|---|---|
| `signature` | 8,192 | OP_PUSHDATA2 (3-byte header) |
| `oppositeHashes` | 8,192 | OP_PUSHDATA2 |
| `nextRoot` | 32 | OP_DATA_32 |
| entry selector `c0d67717` (`spend`) | 4 | OP_DATA_4 |
| redeem script (P2SH) | 28,074 | OP_PUSHDATA2 |

The total is 44,505 bytes, against a consensus maximum of 250,000. The
witness is not hashed into `M` (§1), so it cannot be committed to by the
signature it carries. §7.6 shows that this creates no malleability of the
successor outpoint.

## 6. Verification (what the contract does, in order)

The `spend` entry runs the following. Any failed `require` aborts the whole
script.

1. **Successor rules** (`../SUCCESSOR-RULES.md`, byte-identical to the
   baseline; `run_study.py verify` checks this):
   - there are 1 or 2 outputs;
   - output 0 is this same template with state `nextRoot`;
   - `nextRoot != root`;
   - no output carries a covenant id;
   - `outputs[0].value + outputs[1].value + MAX_FEE ≥` the vault input's
     value, with MAX_FEE = 0.5 KAS.
2. **Digest.** Compute `M` from introspection (§1). The input and output
   counts are bounded by 16 each and `require`d, never truncated.
3. Require `len(signature) = 8192` and `len(oppositeHashes) = 8192`.
4. For each i in 0 .. 256:
   - `R_i = SHA256(signature[32i .. 32i+32])`;
   - `O_i = oppositeHashes[32i .. 32i+32]`;
   - `(P'[i][0], P'[i][1]) = (R_i, O_i)` if `m_i = 0`, otherwise `(O_i, R_i)`.
5. Compute the §4 root of `P'` and require it to equal the stored `root`.

Steps 4 and 5 are the reference verifier: `schemes.lamport_leaves` plus
`hash_list_root`, and the `verify` function of `v5ref.rs`.

## 7. Security assumptions and argument

### 7.1 Assumptions

| # | Assumption | Used for |
|---|---|---|
| A1 | SHA-256 is preimage resistant on 32-byte inputs (one-wayness of `P = SHA256(s)`) | No one learns an unrevealed secret from its public hash. |
| A2 | SHA-256 is second-preimage resistant on 1,024-byte and 512-byte inputs | A forger cannot find a different `P'` with the honest key's root. |
| A3 | SHA-256 is collision resistant | Needed only if a key holder wants two keys with one root; this is not a threat to the holder. The contract comment states the conservative A3. |
| A4 | HMAC-SHA256 keyed with the seed is a PRF | §2.2 secrets are independent and uniform to anyone without the seed. |
| A5 | The digest binds the transaction: SHA-256 collision resistance over the TX-DIGEST-FORMAT preimage | One signature authorizes one transaction. |
| A6 | Each key signs at most one digest | Wallet discipline (signing log); not enforceable on chain. |

No assumption about elliptic curves or discrete logarithms is made.

### 7.2 One-time unforgeability

Suppose a forger has seen the honest witness for `M`, which reveals
`s[i][m_i]` and `P[i][1 - m_i]` for all i, and wants a witness for some
`M' ≠ M` that passes §6 steps 3–5. Two cases cover every attempt.

**Case 1: the forger's leaves `P'` equal the honest `P`.** Then at every
position where `m'_i ≠ m_i` (there is at least one), the forger must supply
`x` with `SHA256(x) = P[i][1 - m_i]`. That is a preimage of an unrevealed
hash, so it is excluded by A1.

**Case 2: `P' ≠ P` and `root(P') = root`.** Then either some chunk input
differs while its `chunkRoot` is unchanged, or the 512-byte root input
differs while the root is unchanged. Either is a second preimage against an
honestly generated target (A2).

A digest cannot be chosen freely either. `M'` must be the digest of the
transaction that carries the witness (§1). Steering it toward a convenient
bit pattern means grinding SHA-256 outputs, and every candidate still needs
Case 1 or Case 2.

### 7.3 Domain separation

| Hash use | Input length | Separation |
|---|---|---|
| Transaction digest `M` | variable, ≥ 30 bytes | leading tag `KaspaLamportVault/tx-digest/v1` |
| Secret derivation | HMAC, 38-byte message | label `KaspaLamportVault/v5/secret`, fixed-width fields |
| Public hash `P` | exactly 32 | none: fixed length |
| `chunkRoot` | exactly 1,024 | none: fixed length |
| `root` | exactly 512 | none: fixed length |

Inside the key commitment, the three hash levels take inputs of three
different fixed lengths. Equal SHA-256 inputs must have equal length, so a
value valid at one level can never be reused as an input at another level.
Changing these levels would change every root, so they stay untagged; this
also keeps the on-chain verifier unchanged.

The leaf hashes take any 32-byte value, and the verifier never hashes
anything else at that level. A signature is only ever produced over a `M`
that the contract recomputes, and `M` begins with its own tag. An attacker
therefore cannot obtain a Lamport signature on a value of their choosing
that this verifier would accept for another purpose.

Across generations, accounts and seeds, the HMAC message includes `a` and
`g`, so keys are independent under A4. Two vaults never share a secret.

### 7.4 Every bit is authenticated

Changing any single bit `m_i` requires the other secret `s[i][1 - m_i]`.
For v5 and v3, the study's bit-coverage suite runs one debugger case per bit
position, 256 cases (`study_oracle.bit_coverage_cases`). Each case submits
the original transaction, whose digest is `M`, with a genuine witness over
`M` with exactly bit i flipped. The official engine must reject all 256. r1,
which signs only 128 bits, has 128 such forgeries accepted, as intended.
This shows the suite detects unauthenticated bits.

### 7.5 One-time use and reuse consequences

Signing two digests `M1 ≠ M2` with one key reveals both secrets at every bit
where they differ, about 128 bits on average. An attacker can then sign any
digest that agrees with `M1` or `M2` on every remaining bit. Grinding such a
digest is cheap when many bits are open. The wallet therefore:

- commits each generation to one digest in a write-ahead log before signing
  (re-signing the same digest is byte-identical and reveals nothing new);
- never fee-bumps by re-signing: fee bumps are made by a child transaction
  (CPFP);
- retires every generation found spent during a seed-only recovery.

The one-key-one-digest rule is also why a generation can spend only one
output. The digest commits to the active input index, so two vault inputs
at one root would need two signatures.

### 7.6 Transaction-id non-malleability

Kaspa transaction version 1 ids (`id_v1` in rusty-kaspa
`consensus/core/src/hashing/tx.rs`) exclude the signature scripts, the
compute budgets and the mass commitment. Every field the id does hash is
also in `M` (§1). So once `M` is fixed, the transaction id is fixed. The
successor outpoint `(txid, 0)` is therefore known before signing, and a
relayer cannot change it by re-encoding the witness or altering the compute
budget. A changed budget either still validates under the same id or makes
the transaction invalid.

### 7.7 Generic attack cost and multi-target loss

Assume an ideal 256-bit hash:

- A classical preimage costs about 2^256 hash evaluations per target.
- A second preimage costs about 2^256.
- Grover's algorithm gives a quadratic speed-up, to about 2^128.

An attacker who targets any of `T` public hashes at once gains a factor of
`T`, a loss of `log2(T)` bits. The only useful targets are unrevealed hashes
of keys that still guard funds:

- the 256 revealed opposites while a spend is pending;
- the hashes of an output left at an already-used generation.

With `N` such generations in total, `T ≤ 512 · N`. For example, `N = 2^20`
costs at most 29 bits.

Before its spend, a generation publishes only `root`. Its leaf hashes are
not visible.

### 7.8 Not claimed

- **Seed protection.** Theft of the seed is total compromise.
- **Seed-only recovery.** It cannot detect a signature that left the device
  but is neither in the mempool nor in the signing log (`../wallet/WALLET.md`,
  Recovery).
- **Pre-existing outputs.** Outputs that sit at an already-used generation
  stay protected by A1/A2, but the owner cannot spend them without key
  reuse. In practice they are stranded.
- **Statefulness.** Like every Lamport/OTS deployment, the scheme is
  stateful. Restoring an old signing log from backup without the newer
  records reintroduces reuse risk.

## 8. Known-answer values

`run_study.py verify` fails if either block below differs from the Rust
reference output.

### 8.1 Key format (test seed)

The block below is `v5ref kat` output. The KAT message is
`SHA256("KaspaLamportVault/v5-key-format/kat")`; `signature` and `opposite`
are the §5 witness for it.

```
s[0][0]                64a3ae745356c3bef1d8e2f16e20980e95f85caa2401b75faaf0ca0096f6d6ab
P[0][0]                aba49d385c981998342676df02bd692583e1fb75b94c6359dd2a7567ced2e496
P[255][1]              484ccbee01de1537fe99be42e564a99c669d4b5739dac64ac972c2a846779c49
chunkRoot[0]           0f4ba6652524c673bd66f9e75f74645b95371ac37d9da7874d7739b099226d10
chunkRoot[15]          56cf0d2b7d11683e5bdd86b52f35ca621659cfa4cdc089569b1d5498fcc5eb8d
root (test seed)       95472a7b3a224352853bef829bb3505382006c1c3fdee56425303aca74f391a8
root (next test seed)  10676492622073e0fccf89b0bb21613370a7d491c9e5a3dde058224ba0a88e4d
KAT message            548bbec5e5a1133dbe86b9120f91cc8be674e2fb09df0d0e3376a25654e6db5b
SHA256(signature)      140e5e790b3582b478e685b0eac72596881b935ac143f792ffed37ff55239b5d
SHA256(opposite)       888d826cd2794819ede2b8e7f935a4412a3cab4bab9b1202a57496a6792d68cc
```

The test-seed root `95472a7b…` is the constructor argument of the v4/v5/v6
contracts in this study.

### 8.2 Wallet derivation (§2.2, public test seed)

The block below is `v5ref wallet-kat` output. Its HMAC is an independent
RFC 2104 implementation over the `sha2` crate. The seed is
`SHA256("KaspaLamportVault/v5-wallet/kat-seed")`, which is public, so it is
never to be used for funds. `s[aA][gG][i][b]` is `s[A][G][i][b]` of §2.2,
and `root[aA][gG]` is that key's §4 root. `../wallet/test_lifecycle.py`
checks the Python wallet against this block.

```
master_seed            d4f92ff065c43f81ae5bc65019e1f5c9378a6724ddfe9df9461204924f3041ea
s[a0][g0][0][0]        7500456205be0abebe21ce2eeabb51c1e7bc7fbec4de4ac02a274f26854efa8b
s[a0][g0][0][1]        ffb3f54fbf6bd490a3a42396db3dc3329885622455f0be1bd77529515a984ed2
s[a0][g0][255][1]      de5e64f30da4634eeb100a50f6f09f7f076266fd4916c2640669fe95deb76c64
s[a0][g1][0][0]        d37ea3d5bb4b1ade5e4273d679b6ca2b9aef8f659c4fffc77992b56fc2ff3e06
s[a1][g0][0][0]        b234da550f3f7c73029497bbd3634800dfa6bc1ce4e605beded60b447f2cfa08
root[a0][g0]           18d33bd634845826eb13069e872b0a1e25145d459b13b1af05a4191d5236b7c9
root[a0][g1]           30e732ab3c4090da235948aff6e51a984af2b35121ececbaddbdb5fae1f6608a
root[a1][g0]           3640a0496176a101cf4aac6a0ff81f7595c059bb34d8dd2d0aaaa7829486a726
```
