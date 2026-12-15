"""Design D testnet-10 wallet layer (experimental, TESTNET ONLY).

Keys are v5's wallet derivation (dwallet/keys.py over a random 32-byte
master seed kept in state/seed.hex). Every signature is preceded by a
durable entry in the rolling pending journal (dwallet/journal.py): one
digest per (account, generation). Transactions are built with the Design D
oracle model (d_model.py, dwallet/builder.py) and submitted by the Rust
harness (net/dnet), which reuses the shared Design D builder
(measure/src/design_d.rs). The user-facing wallet is dwallet/vault.py; this
layer drives the on-chain test scenarios.
"""
import hashlib
import json
import os
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))

from dwallet import builder  # noqa: E402
from dwallet.builder import FeeCapError, capped_fee  # noqa: E402
from dwallet.dnet_cli import DNET, dnet, submit_record  # noqa: E402
from dwallet.journal import JournalMissingError, KeyReuseError, PendingJournal  # noqa: E402
from dwallet.keys import VaultKeys  # noqa: E402

m = builder.m
STATE = HERE / "state"
RESULTS = HERE / "results"
ARTIFACT = m.ARTIFACT
NONE = m.NONE
KAS = m.KAS
MAX_FEE = m.MAX_FEE


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def log_event(kind: str, data) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": kind, **data}
    with open(RESULTS / "testnet-log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
    print(f"[{kind}] {json.dumps(data, sort_keys=True)[:400]}", flush=True)


def master_seed(path: Path):
    """(seed, created): a new random seed is created only where none exists."""
    if path.exists():
        return bytes.fromhex(path.read_text().strip()), False
    STATE.mkdir(parents=True, exist_ok=True)
    path.write_text(os.urandom(32).hex())
    return bytes.fromhex(path.read_text().strip()), True


def open_journal(path: Path, fresh: bool) -> PendingJournal:
    """A journal is created only with a new seed; for an existing seed a
    missing journal is an error (recover), never a silent fresh start."""
    if fresh and not path.exists():
        return PendingJournal.create(path)
    return PendingJournal.open(path)


class Wallet:
    """`prefix` selects an independent seed, journal and chain state
    (state/<prefix>seed.hex, ...): the disposable race lineage uses its own."""

    def __init__(self, prefix=""):
        self.prefix = prefix
        self.seed, fresh = master_seed(STATE / f"{prefix}seed.hex")
        self.journal = open_journal(STATE / f"{prefix}journal.jsonl", fresh)
        self.keys = VaultKeys(self.seed)
        self.t = self.keys.template
        self.chain_path = STATE / f"{prefix}chain.json"
        self.chain = json.loads(self.chain_path.read_text()) if self.chain_path.exists() else {}

    # ------------------------------------------------------------ keys
    def key(self, account: int, g: int):
        return self.keys.key(account, g)

    def root(self, account, g):
        return self.keys.root(account, g)

    def script(self, account, g, lineage):
        return self.keys.script(account, g, lineage)

    def sign(self, account, g, tx, next_root, index=0):
        """Commit (account, g) to this digest in the journal, then sign."""
        digest = self.keys.digest(tx, index)
        self.journal.authorize(account, g, digest, tx)
        witness = self.key(account, g).sign(digest)
        assert self.key(account, g).verify(digest, *witness)
        m.set_spend(tx, index, witness, next_root)
        return digest

    # ------------------------------------------------------------ state
    def save(self):
        self.chain_path.write_text(json.dumps(self.chain, indent=1, sort_keys=True))

    def step(self, name):
        return self.chain.get("steps", {}).get(name)

    def done(self, name, data):
        self.chain.setdefault("steps", {})[name] = data
        self.save()

    # ------------------------------------------------------------ network
    def utxos(self, *scripts):
        return dnet("utxos", *scripts)

    def wait_output(self, txid, index, script, timeout=240):
        """Polls the node's UTXO index until (txid, index) is accepted; returns the entry."""
        deadline = time.time() + timeout
        while time.time() < deadline:
            r = self.utxos(script)
            for u in r.get("utxos", []):
                if u["txid"] == txid and u["index"] == index:
                    u["confirmations_daa"] = r["virtual_daa_score"] - u["block_daa_score"]
                    u["node_url"] = r["node_url"]
                    return u
            time.sleep(3)
        raise TimeoutError(f"{txid}:{index} not accepted within {timeout}s")

    def fund(self, outputs, label):
        """The funder pays [(script_hex, value)]; waits for acceptance."""
        path = STATE / "pay.json"
        path.write_text(json.dumps([{"script_hex": s, "value": v} for s, v in outputs]))
        r = dnet("pay", STATE / "funder.key", path)
        log_event("fund", {"label": label, **r})
        if not r.get("node", {}).get("accepted"):
            raise RuntimeError(f"funding {label} rejected: {r}")
        txid = r["node"]["txid"]
        self.wait_output(txid, 0, outputs[0][0])
        return txid

    def submit(self, name, tx, expect_accept, dry_run=False, note=""):
        r = submit_record(name, tx, dry_run)
        if not dry_run:
            log_event("submit", {"name": name, "expect_accept": expect_accept, "note": note, **r})
        return r

    def fee_for(self, name, tx_shape):
        """The fee for a transaction shape, before any signature (builder.fee_of)."""
        return builder.fee_of(tx_shape, lambda probe: self.submit(name + "/probe", probe, None, dry_run=True))


__all__ = ["Wallet", "KeyReuseError", "JournalMissingError", "FeeCapError", "capped_fee", "dnet", "log_event",
           "sha256_file", "m", "NONE", "KAS", "MAX_FEE", "DNET", "STATE", "ARTIFACT"]
