# Lamport vault successor rules — v1

Enforced by `requireSuccessor` in `lamport-message-merkle.sil`, in addition
to (never instead of) the transaction-bound Lamport check of
`TX-DIGEST-FORMAT.md`. Both must succeed.

## State

The vault template has one state field, `byte[32] root`, initialised from
the constructor argument `publicKeyRoot`. The spender passes `nextRoot` in
the witness.

## Rules

1. `tx.outputs.length` is 1 or 2 (`MAX_VAULT_OUTPUTS = 2`).
2. **Output 0 is the successor.** `validateOutputState(0, State { root: nextRoot })`:
   the official SilverScript builtin re-encodes this same redeem script
   (taken from the active input) with the new state and requires output 0's
   script public key to be its P2SH. Any other template, any other root, or
   an ordinary address at output 0 fails.
3. `nextRoot != root`: the current Lamport key cannot be carried forward.
4. Output 1, if present, is the single **payment** output. Its script is free,
   but it is fixed by the Lamport signature (all outputs are in the digest).
5. **No covenant-bearing outputs**: `OpOutputCovenantId(o)` must be the zero
   hash for every output. This also makes the uncommitted authorizing-input
   index necessarily `-1` (see TX-DIGEST-FORMAT.md).
6. **Conservation**: `outputs[0].value + outputs[1].value + MAX_FEE >=
   vaultInput.value`, with `MAX_FEE = 50,000,000` sompi (0.5 KAS).
   Raised from a provisional 0.2 KAS after Task 6 measured a minimum relay
   fee of ~0.33 KAS for a rotation; see COST-MEASUREMENTS.md. At most `MAX_FEE` of the vault's
   own balance can leave other than through the signed successor/payment.

## Why `nextRoot` is bound

`nextRoot` is a witness value, but rule 2 ties it to output 0's script public
key, and that script public key is in the signed digest. A third party cannot
swap `nextRoot` without invalidating the signature.

## Limits (not solved on-chain)

- The contract only prevents `nextRoot == root`. It cannot see older
  generations, so freshness against *all* past roots depends on the off-chain
  derivation using a strictly increasing generation index.
- Additional non-vault inputs are allowed (fee funding). Their value is not
  protected by this contract.
- The payment output is owner-authorised by design; "redirect" protection
  means nobody without the Lamport key can choose it.
