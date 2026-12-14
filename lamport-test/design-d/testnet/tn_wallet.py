"""Design D testnet-10 wallet layer (experimental, TESTNET ONLY).

Keys are v5's wallet derivation (wallet/v5_keys.py: HMAC-SHA256 over a
random 32-byte master seed kept in state/seed.hex). Every signature is
preceded by a durable signing-log entry (wallet/signing_log.py): one digest
per (account, generation), forever. Transactions are built with the Design D
oracle model (d_model.py) and submitted by the Rust harness (net/dnet), which
reuses the shared Design D builder (measure/src/design_d.rs).
"""
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent
DESIGN_D = HERE.parent
LAMPORT = DESIGN_D.parent
sys.path[:0] = [str(DESIGN_D), str(LAMPORT / "wallet")]

import d_model as m  # noqa: E402
import v5_keys  # noqa: E402
from signing_log import KeyReuseError, SigningLog  # noqa: E402

STATE = HERE / "state"
RESULTS = HERE / "results"
DNET = DESIGN_D / "net" / "target" / "release" / "dnet"
ARTIFACT = m.ARTIFACT
NONE = m.NONE
KAS = m.KAS
MAX_FEE = m.MAX_FEE
FEE_MARGIN = 11 / 10  # minimum relay fee + 10 %, as the v5 wallet pays


def sha256_file(path: Path) -> str:
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def log_event(kind: str, data) -> None:
    RESULTS.mkdir(parents=True, exist_ok=True)
    entry = {"time": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "kind": kind, **data}
    with open(RESULTS / "testnet-log.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps(entry, sort_keys=True) + "\n")
    print(f"[{kind}] {json.dumps(data, sort_keys=True)[:400]}", flush=True)


def dnet(*args) -> dict:
    for attempt in range(5):
        done = subprocess.run([str(DNET), *map(str, args)], capture_output=True, text=True)
        out = json.loads(done.stdout.strip().splitlines()[-1])
        if "error" not in out or "node refused" in out["error"] or attempt == 4:
            return out
        time.sleep(3)  # connection problems: retry through the resolver
    return out


def master_seed(path: Path) -> bytes:
    if not path.exists():
        STATE.mkdir(parents=True, exist_ok=True)
        path.write_text(os.urandom(32).hex())
    return bytes.fromhex(path.read_text().strip())


class Wallet:
    """`prefix` selects an independent seed, signing log and chain state
    (state/<prefix>seed.hex, ...): the disposable race lineage uses its own."""

    def __init__(self, prefix=""):
        self.prefix = prefix
        self.seed = master_seed(STATE / f"{prefix}seed.hex")
        self.log = SigningLog(STATE / f"{prefix}signing-log.jsonl")
        self.t = m.Template()
        self.keys = {}
        self.chain_path = STATE / f"{prefix}chain.json"
        self.chain = json.loads(self.chain_path.read_text()) if self.chain_path.exists() else {}

    # ------------------------------------------------------------ keys
    def key(self, account: int, g: int) -> v5_keys.GenerationKey:
        if (account, g) not in self.keys:
            self.keys[(account, g)] = v5_keys.GenerationKey(self.seed, account, g)
        return self.keys[(account, g)]

    def root(self, account, g):
        return self.key(account, g).root

    def script(self, account, g, lineage):
        return self.t.script_hex(self.root(account, g), lineage)

    def sign(self, account, g, tx, next_root, index=0):
        """Commit (account, g) to this digest in the signing log, then sign."""
        digest = m.digest(tx, self.t, index)
        self.log.authorize(account, g, digest, tx)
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
        record = {"name": name, "tx": tx}
        path = STATE / f"{self.prefix}record.json"
        path.write_text(json.dumps(record))
        args = ["submit", ARTIFACT, path] + (["--dry-run"] if dry_run else [])
        r = dnet(*args)
        if not dry_run:
            log_event("submit", {"name": name, "expect_accept": expect_accept, "note": note, **r})
        return r

    def fee_for(self, name, tx_shape):
        """Fee for a transaction shape, decided BEFORE any signature: the
        minimum relay fee of a placeholder-witness dry run (size does not
        depend on witness contents; the probe's failing input commits a larger
        compute budget than the genuine spend, so its fee mass is an upper
        bound) plus 10 %, never above MAX_FEE. A shape whose minimum already
        exceeds MAX_FEE is refused, so no key is ever committed to it."""
        probe = json.loads(json.dumps(tx_shape))
        for i, raw in enumerate(probe["inputs"]):
            if raw.get("d_entry") == "spend":
                m.set_spend(probe, i, (bytes(32 * 256), bytes(32 * 256)), NONE)
        r = self.submit(name + "/probe", probe, None, dry_run=True)
        return capped_fee(r["mass"]["fee_mass"] * MIN_RELAY_SOMPI_PER_GRAM)


class FeeCapError(Exception):
    """The transaction cannot pay its minimum relay fee within MAX_FEE."""


MIN_RELAY_SOMPI_PER_GRAM = 100  # 100,000 sompi/kg (mining/src/mempool/config.rs); node fee estimate agrees


def capped_fee(minimum: int) -> int:
    if minimum > MAX_FEE:
        raise FeeCapError(f"minimum fee {minimum} exceeds MAX_FEE {MAX_FEE}")
    return min(-(-int(minimum * FEE_MARGIN) // 1000) * 1000, MAX_FEE)


__all__ = ["Wallet", "KeyReuseError", "FeeCapError", "capped_fee", "dnet", "log_event", "sha256_file", "m", "NONE", "KAS", "MAX_FEE"]
