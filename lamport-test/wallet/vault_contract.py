"""The pinned v5 vault artifact and its per-generation instantiation.

The wallet only uses the files whose fingerprint the fee-study suite step
recorded after the full security suite passed (../fee-study/artifact_pin.py,
results/artifact-manifest.json). Any byte difference in the .sil source, the
compiled artifact, its redeem template or its test vectors is refused.
"""
import json
from pathlib import Path

import study
from v5_keys import baseline

artifact_pin = study.load("artifact_pin")
ArtifactMismatch = artifact_pin.ArtifactMismatch
VARIANT = "v5-lamport-hashlist-lean"
MAX_FEE = 50_000_000  # sompi; the contract's MAX_FEE (0.5 KAS), unchanged
STATE_PUSH = 0x20     # OP_DATA_32: the state span is one 32-byte push of `root`


class VaultContract:
    def __init__(self, variant: str = VARIANT, manifest: Path = artifact_pin.MANIFEST):
        artifact_pin.check(variant, manifest)
        self.variant = variant
        self.artifact_path = study.STUDY / f"{variant}.json"
        contract = next(iter(json.loads(self.artifact_path.read_text())["contracts"].values()))
        bytecode = bytes(contract["compiled"]["bytecode"])
        span = contract["compiled"]["state_span"]
        if span["len"] != 33 or bytecode[span["offset"]] != STATE_PUSH:
            raise ArtifactMismatch("unexpected state layout: expected one 32-byte root push")
        self._prefix = bytecode[:span["offset"]]
        self._suffix = bytecode[span["offset"] + span["len"]:]

    def redeem(self, root: bytes) -> bytes:
        """Template prefix || push(root) || template suffix (the ABI state span)."""
        if len(root) != 32:
            raise ValueError("root must be 32 bytes")
        return self._prefix + bytes([STATE_PUSH]) + root + self._suffix

    def script_hex(self, root: bytes) -> str:
        """P2SH locking script of the vault generation with this root."""
        return baseline.p2sh_script(self.redeem(root)).hex()

    def spk(self, root: bytes) -> bytes:
        """Versioned script public key bytes, as the transaction digest encodes them."""
        return baseline.spk_bytes(baseline.p2sh_script(self.redeem(root)))

    def digest(self, tx, root: bytes) -> bytes:
        return baseline.tx_digest(tx, self.spk(root))
