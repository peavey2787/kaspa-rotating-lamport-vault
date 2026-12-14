# Lamport vault — measured costs (Task 6)

Measured, not estimated: `measure/` executes the compiled redeem script with
the official `kaspa-txscript 2.2.0` engine (`TxScriptEngine`) and computes
masses with the official `kaspa-consensus-core 2.1.0` `MassCalculator` and
`MAINNET_PARAMS`. It is analysis tooling; the contract is the `.sil` file.

```
cargo build --release --manifest-path lamport-test/measure/Cargo.toml
lamport-test/measure/target/release/lamport-vault-measure lamport-test/lamport-message-merkle.json lamport-test/lamport-message-merkle.test.json valid_rotation_one_input_one_output
```

## Rotation transaction (1 vault input -> 1 successor output)

| Quantity | Measured | Limit / rule |
|---|---|---|
| Redeem script | 79,120 bytes | — |
| Signature script (args + redeem push) | 95,553 bytes | 250,000 consensus max |
| Serialized tx size (`transaction_estimated_serialized_size`) | 95,754 bytes | — |
| Script units consumed | 23,204,719 | — |
| Compute budget committed (`checked_covering_script_units`) | 2,320 | u16 field |
| Compute mass | 328,124 | 500,000 block compute limit |
| Transient mass (raw / normalized) | 383,016 / 191,508 | 1,000,000 raw block limit |
| Storage mass | 10,000 | 500,000 |
| Fee-relevant mass `max(compute, normalized transient)` | 328,124 | — |
| **Minimum relay fee** | **32,812,400 sompi = 0.3281 KAS** | 100,000 sompi / kg (rusty-kaspa 2.1.0 mempool default) |

The script was also re-run under exactly the committed budget's limit and
consumed the same units, so the budget is sufficient and tight.

Compute mass breakdown: 95,754 (size × 1) + 370 (37 SPK bytes × 10) +
232,000 (2,320 budget × 100 grams) = 328,124.

## Comparison with the 0.1114 KAS working estimate

The measured minimum relay fee (0.3281 KAS) is about 2.9× the accepted
0.1114 KAS estimate. This is new measured evidence, so the estimate should be
revisited. About 71% of the fee-relevant mass is script execution (compute
budget), and 29% is transaction size.

## Consequences

- `MAX_FEE` was raised from 0.2 KAS to 0.5 KAS, because 0.2 KAS would make a
  vault-only rotation fail relay.
- One rotation uses about 66% of a block's compute-mass limit, so at most one
  fits per block. Fees above the relay minimum may be needed under load.
- Not established here: whether every opcode and v1 covenant feature used is
  active on mainnet today. The values above are the 2.1.0 crate parameters,
  not an observation of the live network. A testnet broadcast would confirm them.

## Fee reduction

Lower-fee variants with unchanged binding and successor code are measured
in `fee-study/FEE-STUDY.md`. The figures above remain the baseline's.
