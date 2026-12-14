#!/usr/bin/env python3
"""Independent test oracle for the fee-study variants.

Reuses the baseline oracle (../generate_lamport_reconstructed_test.py) for the
transaction digest, fixtures, mutation table and successor scenarios, so every
variant is held to exactly the baseline's 45 security cases. Only key
generation and signing differ per scheme (see schemes.py).

Driven by run_study.py: write_ctor (before compiling) writes <variant>.ctor.json,
write_tests (needs the compiled <variant>.json) writes <variant>.test.json and,
for 256-position Lamport schemes, <variant>.bits.test.json (one case per digest
bit) and <variant>.lamport-cases.json (per-case digests and verdicts for the
independent Rust reference, ../measure/src/bin/v5ref.rs).
"""
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # run with -I: import only this study's own modules
import schemes  # noqa: E402
baseline = schemes.baseline


class StudyVault(baseline.Vault):
    """Baseline vault model with a pluggable one-time signature scheme."""

    def __init__(self, variant: str, scheme):
        self.scheme = scheme
        self.root = scheme.root
        self.next_root = scheme.next_root
        assert self.next_root != self.root
        artifact = json.loads((HERE / f"{variant}.json").read_text())
        contract = next(iter(artifact["contracts"].values()))
        self.redeem = bytes(contract["compiled"]["bytecode"])
        assert self.redeem.count(self.root) == 1, "root must appear exactly once in the template"
        self.spk = baseline.spk_bytes(baseline.p2sh_script(self.redeem))

    def sign(self, tx):
        return self.scheme.sign(self.digest(tx))


def case(name, root, witness, next_root, tx, expect):
    return {
        "name": name,
        "function": "spend",
        "constructor_args": ["0x" + root.hex()],
        "args": ["0x" + w.hex() for w in witness] + ["0x" + next_root.hex()],
        "tx": tx,
        "expect": expect,
    }


def signature_cases(vault, tx):
    digest = vault.digest(tx)
    witness = vault.sign(tx)
    assert vault.scheme.verify(digest, witness)
    nr = vault.next_root
    cases = [case("valid_tx_bound_signature", vault.root, witness, nr, tx, "pass")]
    for name, bad in vault.scheme.tampered(witness):
        assert not vault.scheme.verify(digest, bad), name
        cases.append(case(f"reject_altered_{name}", vault.root, bad, nr, tx, "fail"))
    cases.append(case("reject_altered_root", baseline.flip_byte(vault.root, 0), witness, nr, tx, "fail"))
    other = vault.scheme.sign(baseline.flip_byte(digest, 31))
    # Expectation from the scheme's own verdict: a scheme that leaves the last
    # digest byte unauthenticated (r1) accepts this forgery, and is named so.
    forged = vault.scheme.verify(digest, other)
    name = "accept_forged_signature_over_other_digest" if forged else "reject_signature_over_other_digest"
    cases.append(case(name, vault.root, other, nr, tx, "pass" if forged else "fail"))
    return cases, witness


def mutation_cases(vault, witness):
    base_digest = vault.digest(baseline.base_tx(vault))
    cases = []
    for name, apply in baseline.MUTATIONS.items():
        tx = baseline.base_tx(vault)
        apply(tx)
        assert vault.digest(tx) != base_digest, name
        cases.append(case(f"reject_mutated_{name}", vault.root, witness, vault.next_root, tx, "fail"))
        cases.append(case(f"control_resigned_{name}", vault.root, vault.sign(tx), vault.next_root, tx, "pass"))
    return cases


def successor_cases(vault):
    cases = []
    for name, next_root, edit, expect in baseline.successor_scenarios(vault):
        tx = baseline.base_tx(vault)
        edit(tx)
        cases.append(case(name, vault.root, vault.sign(tx), next_root, tx, expect))
    return cases


def flip_bit(data: bytes, i: int) -> bytes:
    changed = bytearray(data)
    changed[i // 8] ^= 0x80 >> (i % 8)
    return bytes(changed)


def bit_coverage_cases(vault):
    """For every bit position i of the digest: a genuine signature over the
    digest with only bit i flipped, submitted with the original transaction.
    A contract that authenticates bit i must reject it; the expectation is the
    oracle's verdict, so a scheme that skips bits gets 'pass' cases here."""
    tx = baseline.base_tx(vault)
    digest = vault.digest(tx)
    cases = []
    for i in range(256):
        flipped = flip_bit(digest, i)
        witness = vault.scheme.sign(flipped)
        assert vault.scheme.verify(flipped, witness), i
        forged = vault.scheme.verify(digest, witness)
        name = f"{'accept_forged' if forged else 'reject'}_digest_bit_{i:03d}_flipped"
        cases.append(case(name, vault.root, witness, vault.next_root, tx, "pass" if forged else "fail"))
    return cases


def lamport_record(vault, test, digest):
    root = bytes.fromhex(test["constructor_args"][0][2:])
    witness = [bytes.fromhex(a[2:]) for a in test["args"][:2]]
    return {
        "name": test["name"],
        "root": root.hex(),
        "digest": digest.hex(),
        "signature": witness[0].hex(),
        "opposite": witness[1].hex(),
        "lamport_valid": root == vault.root and vault.scheme.verify(digest, witness),
    }


def lamport_records(vault, tests):
    """Each case against its transaction's digest; bit-coverage witnesses also
    against the flipped digest they were made for."""
    records = [lamport_record(vault, t, vault.digest(t["tx"])) for t in tests]
    for t in tests:
        if "_digest_bit_" in t["name"]:
            bit = int(t["name"].split("_digest_bit_")[1][:3])
            records.append(lamport_record(vault, dict(t, name=t["name"] + "/signed_digest"),
                                          flip_bit(vault.digest(t["tx"]), bit)))
    return records


def write_json(path: Path, value):
    path.write_text(json.dumps(value, indent=1) + "\n")


def write_ctor(variant: str):
    root = schemes.for_variant(variant).root
    (HERE / f"{variant}.ctor.json").write_text(json.dumps([{"kind": "bytes", "value": list(root)}]) + "\n")


def write_tests(variant: str):
    vault = StudyVault(variant, schemes.for_variant(variant))
    tests, witness = signature_cases(vault, baseline.base_tx(vault))
    tests += mutation_cases(vault, witness)
    tests += successor_cases(vault)
    write_json(HERE / f"{variant}.test.json", {"tests": tests})
    print(f"{variant}: {len(tests)} cases, root {vault.root.hex()}")
    if not isinstance(vault.scheme, schemes.Lamport):
        return
    bits = bit_coverage_cases(vault)
    write_json(HERE / f"{variant}.bits.test.json", {"tests": bits})
    print(f"{variant}: {sum(t['expect'] == 'fail' for t in bits)}/256 single-bit forgeries rejected by the oracle")
    if vault.scheme.commitment == "hashlist" and vault.scheme.bits == 256:
        write_json(HERE / f"{variant}.lamport-cases.json", lamport_records(vault, tests + bits))

