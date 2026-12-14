# Lamport vault transaction digest — format v1

The contract `lamport-message-merkle.sil` builds this byte string itself from
transaction introspection and signs/verifies `SHA256(preimage)` with the Lamport
key. The spender supplies no message. The off-chain oracle in
`generate_lamport_reconstructed_test.py` builds the same bytes independently.

## Encoding primitives

| Name   | Meaning |
|--------|---------|
| `I64`  | 8 bytes, little-endian two's-complement-free unsigned form. The contract produces it with `x as byte[8]` (OpNum2Bin, size 8). For `0 <= x < 2^63` OpNum2Bin output equals plain u64 little-endian. The contract `require`s every `I64` field to be `>= 0`, so the encoding is always plain u64 LE. |
| `RAW8` | 8 raw bytes as returned by `OpTxInputSeq` (`u64::to_le_bytes`). |
| `H32`  | 32 raw bytes (txid / covenant id, natural `Hash::as_bytes` order). |
| `SPK`  | `I64(len) || bytes`, where `bytes = version(u16 BIG-endian) || script` exactly as `ScriptPublicKey`'s `SpkEncoding::to_bytes` (kaspa-txscript 2.2.0 `lib.rs`). `len` includes the 2 version bytes. |
| `VAR`  | `I64(len) || bytes`. |

Source checks behind these rules (official crates only):

- `kaspa-txscript-2.2.0/src/lib.rs`: `to_bytes = version.to_be_bytes() ++ script`, no length prefix.
- `OpTxInputSeq` pushes `sequence.to_le_bytes()`.
- `OpOutpointTxId` pushes `transaction_id.as_bytes()`.
- `OpInputCovenantId` / `OpOutputCovenantId` push the covenant id or `ZERO_HASH` (32 zero bytes).

## Preimage

```
"KaspaLamportVault/tx-digest/v1"     30 ASCII bytes, fixed domain tag
I64(tx.version)
I64(lockTime)
H20(subnetworkId)                    20 raw bytes (OpTxSubnetId)
I64(gas)
VAR(payload)                         OpTxPayloadLen / OpTxPayloadSubstr
I64(activeInputIndex)
I64(inputCount)
for each input i in 0..inputCount:
    H32(prevTxId) I64(prevIndex) RAW8(sequence) I64(prevAmount)
    SPK(prevScriptPublicKey) H32(inputCovenantId)
I64(outputCount)
for each output o in 0..outputCount:
    I64(value) SPK(scriptPublicKey) H32(outputCovenantId)
```

Excluded: every input signature script (it carries the Lamport signature
itself — circular), sig-op counts / compute commits, UTXO DAA score, coinbase
flag, mass commitment.

Output covenant authorizing-input index is **not** committed:
`OpOutputAuthorizingInput` exists in the VM but is not exposed by the
SilverScript compiler (`opcode_builtin` in `compile/expression/builtin.rs`).
The successor-rule stage must therefore forbid covenant-bearing outputs
(require `OpOutputCovenantId(o) == ZERO_HASH`), which makes the index
necessarily `-1`. Until then, covenant ids are committed but the index is not.

## Bounds

`MAX_INPUTS = 16`, `MAX_OUTPUTS = 16`. The contract `require`s
`inputCount <= MAX_INPUTS` and `outputCount <= MAX_OUTPUTS`; it never silently
truncates. These are design limits of this vault, not consensus limits.

## Message bits

`digest = SHA256(preimage)`; bit `i` (0..255) is bit `7 - (i % 8)` of byte
`i / 8` (MSB-first), unchanged from the earlier verifier.
