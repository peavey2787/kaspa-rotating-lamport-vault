"""Write-ahead signing log: the wallet's guard against Lamport key reuse.

Every signature is preceded by a durable record (flushed and fsynced) that
binds the generation to exactly one transaction digest. A later request for
the same generation is served only if it is the same digest, which reproduces
the identical signature and reveals nothing new. A different digest is
refused. Retired generations (spent, or of unknown history after a
seed-only recovery) refuse every digest.

The log holds no secret material: digests, roots and the unsigned
transaction. It is safe to back up next to the seed, and it should be,
because it lets a restored wallet rebroadcast a signed-but-unconfirmed
transaction instead of signing a second one.
"""
import json
import os
from pathlib import Path


class KeyReuseError(Exception):
    """A second, different signature was requested from a one-time key."""


class SigningLog:
    def __init__(self, path: Path):
        self.path = Path(path)
        self._records = {}
        if self.path.exists():
            for line in self.path.read_text().splitlines():
                record = json.loads(line)
                self._records[(record["account"], record["generation"])] = record

    def record(self, account: int, generation: int):
        return self._records.get((account, generation))

    def authorize(self, account: int, generation: int, digest: bytes, tx) -> None:
        """Commit `generation` to `digest` before any signature exists."""
        existing = self.record(account, generation)
        if existing is None:
            self._append({"account": account, "generation": generation, "digest": digest.hex(), "tx": tx})
            return
        if existing["digest"] != digest.hex():
            raise KeyReuseError(
                f"account {account} generation {generation} is already committed to "
                f"{existing['digest'] or 'retirement'}; refusing digest {digest.hex()}")

    def retire(self, account: int, generation: int, reason: str) -> None:
        """Forbid every future signature by this generation (idempotent)."""
        if self.record(account, generation) is None:
            self._append({"account": account, "generation": generation, "digest": None, "tx": None,
                          "retired": reason})

    def _append(self, record) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with open(self.path, "a", encoding="utf-8") as log:
            log.write(json.dumps(record, sort_keys=True) + "\n")
            log.flush()
            os.fsync(log.fileno())
        self._records[(record["account"], record["generation"])] = record
