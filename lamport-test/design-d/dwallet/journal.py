"""Rolling pending journal: the Design D wallet's guard against Lamport key reuse.

A one-time key leaks when it signs two different digests. The journal makes
every signature durable *before* it exists and keeps it only while it matters:

  pending   (account, generation) is committed to one digest. A request for
            the same digest is allowed (identical signature, nothing new
            revealed); a different digest is refused.
  signed    the signed transaction itself, so a restart rebroadcasts it
            instead of signing again.
  settled   every generation <= g of the account is spent and final: refused
            forever. Pending entries <= g are dropped (the "rolling" part).
            The settled mark is one line per account, never dropped.
  quarantine  the generation may have signed something the journal does not
            know (seed-only recovery): refused until an explicit release.

Integrity: every line carries the SHA-256 of its body; the first line is a
header. A missing journal, a bad checksum, a torn line or a header mismatch
raises, so a lost or damaged journal is never silently treated as empty.
Holds no secrets: digests, txids and public transactions only.
"""
import hashlib
import json
import os
from pathlib import Path

FORMAT = "design-d-pending-journal/v1"
FINALITY_DEPTH = 432_000  # DAA: 12 h finality x 10 BPS (kaspa-consensus-core 2.1.0 config/constants.rs, bps.rs)


class JournalError(Exception):
    """The journal cannot be used as it is."""


class JournalMissingError(JournalError):
    """No journal where one must exist: run recovery, never start empty."""


class JournalCorruptError(JournalError):
    """A line fails its checksum or does not parse."""


class KeyReuseError(JournalError):
    """A second, different signature was requested from a one-time key."""


class QuarantinedError(JournalError):
    """The generation may already have signed an unknown transaction."""


def _line(body) -> str:
    text = json.dumps(body, sort_keys=True, separators=(",", ":"))
    return json.dumps({"body": body, "sha256": hashlib.sha256(text.encode()).hexdigest()}, sort_keys=True) + "\n"


def _parse(line: str, number: int):
    try:
        wrapped = json.loads(line)
        body = wrapped["body"]
        text = json.dumps(body, sort_keys=True, separators=(",", ":"))
        valid = hashlib.sha256(text.encode()).hexdigest() == wrapped["sha256"]
    except (ValueError, KeyError, TypeError) as e:
        raise JournalCorruptError(f"line {number} does not parse: {e}") from e
    if not valid:
        raise JournalCorruptError(f"line {number} fails its checksum")
    return body


class PendingJournal:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.pending = {}     # (account, generation) -> {"digest", "tx", "txid"}
        self.settled = {}     # account -> {"generation", "txid", "reason"}
        self.quarantined = {}  # (account, generation) -> {"reason", "spenders": mempool txids seen at recovery}

    # ------------------------------------------------------------ lifecycle
    @classmethod
    def create(cls, path: Path, settled=None, quarantined=None):
        """A new journal; refuses to replace an existing one. `settled` and
        `quarantined` seed it during recovery."""
        journal = cls(path)
        if journal.path.exists():
            raise JournalError(f"{journal.path} already exists; open it instead")
        bodies = [{"kind": "header", "format": FORMAT}]
        bodies += [{"kind": "settled", "account": a, **s} for a, s in (settled or {}).items()]
        bodies += [{"kind": "quarantine", "account": a, "generation": g, **q}
                   for (a, g), q in (quarantined or {}).items()]
        journal._rewrite(bodies)
        return cls.open(path)

    @classmethod
    def open(cls, path: Path):
        journal = cls(path)
        if not journal.path.exists():
            raise JournalMissingError(f"{journal.path} is missing: recover from the chain, never start empty")
        raw = journal.path.read_bytes().decode("utf-8", errors="strict")
        if raw and not raw.endswith("\n"):
            raise JournalCorruptError("the last line is torn (no newline)")
        lines = raw.splitlines()
        bodies = [_parse(line, n + 1) for n, line in enumerate(lines)]
        if not bodies or bodies[0] != {"kind": "header", "format": FORMAT}:
            raise JournalCorruptError("missing or unknown header")
        for body in bodies[1:]:
            journal._apply(body)
        return journal

    # ------------------------------------------------------------ queries
    def record(self, account: int, generation: int):
        return self.pending.get((account, generation))

    def high_water(self, account: int) -> int:
        """Highest generation of `account` that is settled; -1 if none."""
        return self.settled.get(account, {}).get("generation", -1)

    # ------------------------------------------------------------ writes
    def authorize(self, account: int, generation: int, digest: bytes, tx) -> None:
        """Commit (account, generation) to `digest` before any signature exists."""
        if generation <= self.high_water(account):
            raise KeyReuseError(f"account {account} generation {generation} is settled (spent and final)")
        if (account, generation) in self.quarantined:
            raise QuarantinedError(f"account {account} generation {generation} is quarantined: "
                                   f"{self.quarantined[(account, generation)]['reason']}")
        existing = self.record(account, generation)
        if existing is None:
            self._append({"kind": "pending", "account": account, "generation": generation,
                          "digest": digest.hex(), "tx": tx})
        elif existing["digest"] != digest.hex():
            raise KeyReuseError(f"account {account} generation {generation} is committed to "
                                f"{existing['digest']}; refusing digest {digest.hex()}")

    def attach_signed(self, account: int, generation: int, signed_tx, txid: str) -> None:
        """Keep the signed transaction so a restart rebroadcasts it."""
        if self.record(account, generation) is None:
            raise JournalError(f"account {account} generation {generation} has no pending entry")
        self._append({"kind": "signed", "account": account, "generation": generation, "tx": signed_tx,
                      "txid": txid})

    def settle_through(self, account: int, generation: int, txid, reason: str) -> None:
        """Generations <= `generation` never sign again; their entries roll off."""
        if generation <= self.high_water(account):
            return
        bodies = [{"kind": "header", "format": FORMAT}]
        settled = {**self.settled, account: {"generation": generation, "txid": txid, "reason": reason}}
        bodies += [{"kind": "settled", "account": a, **s} for a, s in settled.items()]
        bodies += [{"kind": "quarantine", "account": a, "generation": g, **q}
                   for (a, g), q in self.quarantined.items() if not (a == account and g <= generation)]
        for (a, g), entry in self.pending.items():
            if not (a == account and g <= generation):
                bodies += self._pending_bodies(a, g, entry)
        self._rewrite(bodies)
        reopened = PendingJournal.open(self.path)
        self.pending, self.settled, self.quarantined = reopened.pending, reopened.settled, reopened.quarantined

    def release(self, account: int, generation: int, statement: str) -> None:
        if (account, generation) not in self.quarantined:
            raise JournalError(f"account {account} generation {generation} is not quarantined")
        self._append({"kind": "release", "account": account, "generation": generation, "statement": statement})

    # ------------------------------------------------------------ internals
    @staticmethod
    def _pending_bodies(account, generation, entry):
        bodies = [{"kind": "pending", "account": account, "generation": generation,
                   "digest": entry["digest"], "tx": entry["tx"]}]
        if entry.get("signed") is not None:
            bodies.append({"kind": "signed", "account": account, "generation": generation,
                           "tx": entry["signed"], "txid": entry["txid"]})
        return bodies

    def _apply(self, body) -> None:
        kind, key = body.get("kind"), (body.get("account"), body.get("generation"))
        if kind == "pending":
            self.pending[key] = {"digest": body["digest"], "tx": body["tx"], "signed": None, "txid": None}
        elif kind == "signed":
            self._apply_signed(key, body)
        elif kind == "settled":
            self.settled[body["account"]] = {k: body[k] for k in ("generation", "txid", "reason")}
        elif kind in ("quarantine", "release"):
            self._apply_quarantine(kind, key, body)
        else:
            raise JournalCorruptError(f"unknown entry kind {kind!r}")

    def _apply_signed(self, key, body) -> None:
        if key not in self.pending:
            raise JournalCorruptError(f"signed entry for {key} without its pending entry")
        self.pending[key].update(signed=body["tx"], txid=body["txid"])

    def _apply_quarantine(self, kind, key, body) -> None:
        if kind == "quarantine":
            self.quarantined[key] = {"reason": body["reason"], "spenders": body["spenders"]}
        else:
            self.quarantined.pop(key, None)

    def _append(self, body) -> None:
        with open(self.path, "a", encoding="utf-8", newline="\n") as f:
            f.write(_line(body))
            f.flush()
            os.fsync(f.fileno())
        self._apply(body)

    def _rewrite(self, bodies) -> None:
        """Atomic replace: a crash leaves either the old or the new journal."""
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_name(self.path.name + ".tmp")
        with open(temp, "w", encoding="utf-8", newline="\n") as f:
            f.write("".join(_line(b) for b in bodies))
            f.flush()
            os.fsync(f.fileno())
        os.replace(temp, self.path)
