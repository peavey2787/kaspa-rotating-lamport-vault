"""Artifact pinning: the exact files that passed the security suite.

`run_study.py suite` records each variant's fingerprint only after every one
of its debugger suites passed. `run_study.py measure` and the wallet
(../wallet/vault_contract.py) refuse a variant whose files differ from its
recorded fingerprint, so the measured and the deployed artifacts are the
suite-verified ones, byte for byte.
"""
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
MANIFEST = HERE / "results" / "artifact-manifest.json"


class ArtifactMismatch(Exception):
    """A variant's files are not the ones the security suite passed."""


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def fingerprint(variant: str) -> dict:
    """SHA-256 of the source, compiled artifact, redeem template and test
    vectors, plus the compiler's template hash."""
    artifact = HERE / f"{variant}.json"
    compiled = next(iter(json.loads(artifact.read_text())["contracts"].values()))["compiled"]
    tests = sorted(HERE.glob(f"{variant}*.test.json"))
    return {
        "sil_sha256": _sha256((HERE / f"{variant}.sil").read_bytes()),
        "artifact_sha256": _sha256(artifact.read_bytes()),
        "bytecode_sha256": _sha256(bytes(compiled["bytecode"])),
        "template_hash": bytes(compiled["template_hash"]).hex(),
        "tests_sha256": {path.name: _sha256(path.read_bytes()) for path in tests},
    }


def record(variants) -> None:
    """Pin the variants whose suites just passed; other entries are kept."""
    pinned = json.loads(MANIFEST.read_text()) if MANIFEST.exists() else {"variants": {}}
    pinned["variants"].update({variant: fingerprint(variant) for variant in variants})
    MANIFEST.parent.mkdir(exist_ok=True)
    MANIFEST.write_text(json.dumps(pinned, indent=1, sort_keys=True) + "\n")


def check(variant: str, manifest: Path = MANIFEST) -> dict:
    """The variant's current fingerprint, if it equals the suite-verified one."""
    pinned = json.loads(Path(manifest).read_text())["variants"].get(variant)
    if pinned is None:
        raise ArtifactMismatch(f"{variant}: no suite-verified fingerprint in {Path(manifest).name}")
    current = fingerprint(variant)
    differing = sorted(key for key in current if current[key] != pinned.get(key))
    if differing:
        raise ArtifactMismatch(f"{variant}: {', '.join(differing)} differ from the suite-verified files")
    return current
