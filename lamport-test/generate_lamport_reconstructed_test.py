#!/usr/bin/env python3
"""Generate deterministic disposable vectors for the transaction-bound Lamport verifier.

This is the independent test oracle for lamport-message-merkle.sil. It rebuilds
the digest of TX-DIGEST-FORMAT.md (v1) in Python from the fixture transaction,
signs it with deterministic Lamport keys, and writes debugger test cases.

Prerequisite: compile lamport-message-merkle.sil first; the oracle reads the
compiled redeem script from lamport-message-merkle.json to derive the vault's
P2SH script public key.

Test keys are disposable and derived from a public seed. Many test messages
are signed with the same key here, which is only acceptable because these
keys never protect funds.
"""
import copy
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
SEED = b"silverscript-lamport-dynamic-message-test-v1"
NEXT_SEED = SEED + b"/generation/1"
MAX_FEE = 50_000_000
DOMAIN = b"KaspaLamportVault/tx-digest/v1"
NATIVE_SUBNETWORK_ID = bytes(20)
ZERO_HASH = bytes(32)
SPK_VERSION = 0


def sha(data: bytes) -> bytes:
    return hashlib.sha256(data).digest()


def u64(value: int) -> bytes:
    assert 0 <= value < 2**63
    return value.to_bytes(8, "little")


def var(data: bytes) -> bytes:
    return u64(len(data)) + data


def spk_bytes(script: bytes, version: int = SPK_VERSION) -> bytes:
    return version.to_bytes(2, "big") + script


def p2sh_script(redeem: bytes) -> bytes:
    script_hash = hashlib.blake2b(redeem, digest_size=32).digest()
    return bytes([0xAA, 0x20]) + script_hash + bytes([0x87])


# ---------------------------------------------------------------- Lamport keys

def lamport_keypair(seed: bytes):
    secrets = []
    for i in range(256):
        index = i.to_bytes(2, "big")
        secrets.append((sha(seed + b"/bit/" + index + b"/branch/0"),
                        sha(seed + b"/bit/" + index + b"/branch/1")))
    return secrets


def public_root(secrets) -> bytes:
    return merkle_root([sha(s) for pair in secrets for s in pair])


def merkle_root(leaves):
    level = list(leaves)
    while len(level) > 1:
        level = [sha(level[i] + level[i + 1]) for i in range(0, len(level), 2)]
    return level[0]


def message_bit(message: bytes, i: int) -> int:
    return (message[i // 8] >> (7 - (i % 8))) & 1


def lamport_sign(secrets, message: bytes):
    selected, opposite = [], []
    for i, (zero, one) in enumerate(secrets):
        chosen, other = (zero, one) if message_bit(message, i) == 0 else (one, zero)
        selected.append(chosen)
        opposite.append(sha(other))
    return b"".join(selected), b"".join(opposite)


def lamport_verify(root: bytes, message: bytes, signature: bytes, opposite: bytes) -> bool:
    leaves = []
    for i in range(256):
        chosen = sha(signature[i * 32:(i + 1) * 32])
        other = opposite[i * 32:(i + 1) * 32]
        leaves.extend((chosen, other) if message_bit(message, i) == 0 else (other, chosen))
    return merkle_root(leaves) == root


# ---------------------------------------------------------- transaction digest

def resolve_input_spk(tx_input, vault_spk: bytes) -> bytes:
    if "utxo_script_hex" in tx_input:
        return spk_bytes(bytes.fromhex(tx_input["utxo_script_hex"]))
    return vault_spk


def hash32(value) -> bytes:
    return bytes.fromhex(value) if value else ZERO_HASH


def tx_digest(tx, vault_spk: bytes) -> bytes:
    """Independent implementation of digest format v1 (debugger fixtures:
    native subnetwork, gas 0, empty payload, script version 0)."""
    preimage = bytearray(DOMAIN)
    preimage += u64(tx["version"]) + u64(tx["lock_time"])
    preimage += NATIVE_SUBNETWORK_ID + u64(0) + var(b"")
    preimage += u64(tx["active_input_index"]) + u64(len(tx["inputs"]))
    for tx_input in tx["inputs"]:
        preimage += bytes.fromhex(tx_input["prev_txid"]) + u64(tx_input["prev_index"])
        preimage += tx_input["sequence"].to_bytes(8, "little") + u64(tx_input["utxo_value"])
        preimage += var(resolve_input_spk(tx_input, vault_spk)) + hash32(tx_input.get("covenant_id"))
    preimage += u64(len(tx["outputs"]))
    for output in tx["outputs"]:
        preimage += u64(output["value"]) + var(spk_bytes(bytes.fromhex(output["script_hex"])))
        preimage += hash32(output.get("covenant_id"))
    return sha(bytes(preimage))


# --------------------------------------------------------------- vault model

class Vault:
    """Current key, successor key and compiled template, all derived here."""

    def __init__(self):
        self.secrets = lamport_keypair(SEED)
        self.root = public_root(self.secrets)
        self.next_root = public_root(lamport_keypair(NEXT_SEED))
        assert self.next_root != self.root
        artifact = json.loads((HERE / "lamport-message-merkle.json").read_text())
        contract = next(iter(artifact["contracts"].values()))
        self.redeem = bytes(contract["compiled"]["bytecode"])
        assert self.redeem.count(self.root) == 1, "root must appear exactly once in the template"
        self.spk = spk_bytes(p2sh_script(self.redeem))

    def successor_script(self, next_root: bytes) -> bytes:
        """Same template with the state root replaced (oracle-side derivation)."""
        return p2sh_script(self.redeem.replace(self.root, next_root))

    def digest(self, tx) -> bytes:
        return tx_digest(tx, self.spk)

    def sign(self, tx):
        return lamport_sign(self.secrets, self.digest(tx))


# --------------------------------------------------------------- base fixture

PAYMENT_SCRIPT = "aa20" + "44" * 32 + "87"
ORDINARY_SCRIPT = "aa20" + "33" * 32 + "87"
ROTATION_CASE = "valid_rotation_one_input_one_output"


def base_tx(vault):
    return {
        "version": 1,
        "lock_time": 0,
        "active_input_index": 0,
        "inputs": [
            {"prev_txid": "11" * 32, "prev_index": 0, "sequence": 0, "utxo_value": 100_000_000},
            {"prev_txid": "22" * 32, "prev_index": 3, "sequence": 0, "utxo_value": 5_000_000,
             "utxo_script_hex": "51", "covenant_id": "66" * 32},
        ],
        "outputs": [
            {"value": 90_000_000, "script_hex": vault.successor_script(vault.next_root).hex()},
            {"value": 14_000_000, "script_hex": PAYMENT_SCRIPT},
        ],
    }


def mutate(path, value):
    def apply(tx):
        target = tx
        for key in path[:-1]:
            target = target[key]
        target[path[-1]] = value
    return apply


def add_input(tx):
    tx["inputs"].append({"prev_txid": "55" * 32, "prev_index": 1, "sequence": 0,
                         "utxo_value": 1_000, "utxo_script_hex": "51"})


def drop_payment_output(tx):
    tx["outputs"][0]["value"] += tx["outputs"].pop()["value"]


def covenant_on_output(index):
    """A covenant output must be a valid continuation of an input covenant
    (consensus rejects arbitrary ids), so carry input 1's covenant forward."""
    def apply(tx):
        tx["outputs"][index]["covenant_id"] = tx["inputs"][1]["covenant_id"]
        tx["outputs"][index]["authorizing_input"] = 1
    return apply


def rotation_only(tx):
    """Realistic rotation: the vault alone, one successor output, MAX_FEE paid."""
    del tx["inputs"][1:]
    del tx["outputs"][1:]
    tx["outputs"][0]["value"] = tx["inputs"][0]["utxo_value"] - MAX_FEE


def move_vault_to_index_1(tx):
    tx["inputs"].reverse()
    tx["active_input_index"] = 1


# Transaction-binding mutations: re-signed control must still pass.
MUTATIONS = {
    "input_outpoint_txid": mutate(["inputs", 1, "prev_txid"], "23" * 32),
    "input_outpoint_index": mutate(["inputs", 0, "prev_index"], 1),
    "input_sequence": mutate(["inputs", 1, "sequence"], 1),
    "input_amount": mutate(["inputs", 1, "utxo_value"], 5_000_001),
    "input_locking_script": mutate(["inputs", 1, "utxo_script_hex"], "5151"),
    "input_covenant_id": mutate(["inputs", 1, "covenant_id"], "67" * 32),
    "output_value": mutate(["outputs", 0, "value"], 89_999_999),
    "output_locking_script": mutate(["outputs", 1, "script_hex"], "aa20" + "45" * 32 + "87"),
    "tx_version": mutate(["version"], 0),
    "locktime": mutate(["lock_time"], 1),
    "input_count": add_input,
    "output_count": drop_payment_output,
    "active_input_index": move_vault_to_index_1,
}

NOT_EXECUTABLE = {
    "subnetwork_id": "debugger builds every tx with the native subnetwork id",
    "gas": "debugger builds every tx with gas 0",
    "payload": "debugger builds every tx with an empty payload",
    "output_script_version": "debugger builds every script public key with version 0",
}


# ------------------------------------------------------------------ test cases

def case(name, root, signature, opposite, next_root, tx, expect):
    return {
        "name": name,
        "function": "spend",
        "constructor_args": ["0x" + root.hex()],
        "args": ["0x" + signature.hex(), "0x" + opposite.hex(), "0x" + next_root.hex()],
        "tx": tx,
        "expect": expect,
    }


def flip_byte(data: bytes, index: int) -> bytes:
    changed = bytearray(data)
    changed[index] ^= 1
    return bytes(changed)


def signature_cases(vault, tx):
    digest = vault.digest(tx)
    signature, opposite = vault.sign(tx)
    assert lamport_verify(vault.root, digest, signature, opposite)
    other_sig, other_opp = lamport_sign(vault.secrets, flip_byte(digest, 31))
    nr = vault.next_root
    return [
        case("valid_tx_bound_signature", vault.root, signature, opposite, nr, tx, "pass"),
        case("reject_altered_lamport_secret", vault.root, flip_byte(signature, 0), opposite, nr, tx, "fail"),
        case("reject_altered_opposite_hash", vault.root, signature, flip_byte(opposite, 8191), nr, tx, "fail"),
        case("reject_altered_merkle_root", flip_byte(vault.root, 0), signature, opposite, nr, tx, "fail"),
        case("reject_signature_over_other_digest", vault.root, other_sig, other_opp, nr, tx, "fail"),
    ], signature, opposite


def mutation_cases(vault, signature, opposite):
    base_digest = vault.digest(base_tx(vault))
    cases = []
    for name, apply in MUTATIONS.items():
        mutated = base_tx(vault)
        apply(mutated)
        assert vault.digest(mutated) != base_digest, name
        nr = vault.next_root
        cases.append(case(f"reject_mutated_{name}", vault.root, signature, opposite, nr, mutated, "fail"))
        cases.append(case(f"control_resigned_{name}", vault.root, *vault.sign(mutated), nr, mutated, "pass"))
    return cases


def set_output(index, **fields):
    def apply(tx):
        tx["outputs"][index].update(fields)
    return apply


def successor_scenarios(vault):
    """(name, next_root argument, tx edit, expect). Every tx is correctly
    Lamport-signed, so a failure can only come from the successor rules."""
    other_root = public_root(lamport_keypair(SEED + b"/generation/2"))
    tampered_template = bytearray(vault.redeem.replace(vault.root, vault.next_root))
    tampered_template[-1] ^= 1
    nr = vault.next_root
    return [
        ("valid_successor_next_root", nr, lambda tx: None, "pass"),
        ("valid_successor_only_no_payment", nr, drop_payment_output, "pass"),
        (ROTATION_CASE, nr, rotation_only, "pass"),
        ("reject_ordinary_output_replaces_successor", nr, set_output(0, script_hex=ORDINARY_SCRIPT), "fail"),
        ("reject_successor_root_differs_from_argument", other_root,
         lambda tx: None, "fail"),
        ("reject_successor_with_other_root", nr,
         set_output(0, script_hex=vault.successor_script(other_root).hex()), "fail"),
        ("reject_successor_reusing_current_root", vault.root,
         set_output(0, script_hex=vault.successor_script(vault.root).hex()), "fail"),
        ("reject_successor_wrong_locking_script", nr,
         set_output(0, script_hex=p2sh_script(bytes(tampered_template)).hex()), "fail"),
        ("reject_successor_moved_to_output_1", nr,
         lambda tx: tx["outputs"].reverse(), "fail"),
        ("reject_balance_leaked_to_fee", nr,
         set_output(0, value=100_000_000 - 14_000_000 - MAX_FEE - 1), "fail"),
        ("accept_fee_at_max_fee", nr,
         set_output(0, value=100_000_000 - 14_000_000 - MAX_FEE), "pass"),
        ("reject_balance_split_to_extra_output", nr,
         lambda tx: (set_output(0, value=45_000_000)(tx),
                     tx["outputs"].append({"value": 45_000_000, "script_hex": ORDINARY_SCRIPT})), "fail"),
        ("reject_covenant_on_successor_output", nr, covenant_on_output(0), "fail"),
        ("reject_covenant_on_payment_output", nr, covenant_on_output(1), "fail"),
    ]


def successor_cases(vault):
    cases = []
    for name, next_root, edit, expect in successor_scenarios(vault):
        tx = base_tx(vault)
        edit(tx)
        cases.append(case(name, vault.root, *vault.sign(tx), next_root, tx, expect))
    return cases


def write_json(name, data):
    (HERE / name).write_text(json.dumps(data, indent=2) + "\n")


def main():
    vault = Vault()
    tx = base_tx(vault)

    tests, signature, opposite = signature_cases(vault, tx)
    tests += mutation_cases(vault, signature, opposite)
    tests += successor_cases(vault)

    write_json("lamport-message-constructor-args.json", [{"kind": "bytes", "value": list(vault.root)}])
    write_json("lamport-message-merkle.test.json", {"tests": tests})
    write_json("lamport-message-manifest.json", {
        "scheme": "Lamport OTS, reconstructed 512-leaf Merkle tree, transaction-bound digest v1",
        "digest_format": "TX-DIGEST-FORMAT.md",
        "successor_rules": "SUCCESSOR-RULES.md",
        "base_tx_digest": vault.digest(tx).hex(),
        "vault_script_public_key": vault.spk.hex(),
        "merkle_root": vault.root.hex(),
        "next_merkle_root": vault.next_root.hex(),
        "test_count": len(tests),
        "mutations_not_executable_in_debugger": NOT_EXECUTABLE,
        "warning": "Deterministic disposable test vectors only. Never use for funds.",
    })
    print(f"Base tx digest: {vault.digest(tx).hex()}")
    print(f"Wrote {len(tests)} test cases.")


if __name__ == "__main__":
    main()
