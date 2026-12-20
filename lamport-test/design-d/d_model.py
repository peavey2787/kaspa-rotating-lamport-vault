"""Design D oracle model (Python side; experimental, test keys only).

Keys, signing and the transaction digest are v5's: test key derivation
(V5-KEY-FORMAT.md 2.3), the hash-list root and TX-DIGEST-FORMAT v1 are
imported from the baseline oracle and fee-study schemes, not reimplemented.
Covenant ids come only from the official Rust covenant_id() (dvault covid).
"""
import importlib.util
import json
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
LAMPORT = HERE.parent
DVAULT = LAMPORT / "measure" / "target" / "release" / "dvault"
ARTIFACT = HERE / "d-lineage-vault.json"
INBOX_SOURCE = HERE / "d-inbox.sil"
SILVERC = LAMPORT.parent / "silverscript-master" / "target" / "release" / "silverc"


def _load(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


schemes = _load("schemes", LAMPORT / "fee-study" / "schemes.py")
baseline = schemes.baseline
sha = baseline.sha

NONE = bytes(32)
MAX_FEE = baseline.MAX_FEE
KAS = 100_000_000
STATE_START, STATE_END = 1, 67  # state span: 0x20 root 0x20 lineage


def as_bytes(value) -> bytes:
    """32-byte values arrive as bytes or as covenant-id hex strings."""
    return bytes.fromhex(value) if isinstance(value, str) else value


def hx(data) -> str:
    return "0x" + as_bytes(data).hex()


class Key:
    """One-time Lamport key of generation `label` (v5 test derivation)."""

    def __init__(self, label: str):
        self.secrets = baseline.lamport_keypair(baseline.SEED + b"/design-d/" + label.encode())
        leaves = [sha(s) for pair in self.secrets for s in pair]
        self.root = schemes.hash_list_root(leaves, per_chunk=32)

    def sign(self, digest: bytes):
        return list(baseline.lamport_sign(self.secrets, digest))

    def verify(self, digest: bytes, witness) -> bool:
        leaves = schemes.lamport_leaves(digest, witness[0], witness[1], 256)
        return schemes.hash_list_root(leaves, per_chunk=32) == self.root


class Template:
    """Compiled D bytecode with the state span replaced per (root, lineage)."""

    def __init__(self):
        artifact = json.loads(ARTIFACT.read_text())
        contract = next(iter(artifact["contracts"].values()))
        assert contract["compiled"]["state_span"] == {"offset": STATE_START, "len": STATE_END - STATE_START}
        self.bytecode = bytes(contract["compiled"]["bytecode"])
        assert self.bytecode[STATE_START] == 0x20 and self.bytecode[STATE_START + 33] == 0x20

    def redeem(self, root: bytes, lineage: bytes) -> bytes:
        state = b"\x20" + as_bytes(root) + b"\x20" + as_bytes(lineage)
        return self.bytecode[:STATE_START] + state + self.bytecode[STATE_END:]

    def script_hex(self, root: bytes, lineage: bytes) -> str:
        return baseline.p2sh_script(self.redeem(root, lineage)).hex()


def push(data: bytes) -> bytes:
    """Canonical data push (OP_DATA_n, OP_PUSHDATA1, OP_PUSHDATA2)."""
    if len(data) < 0x4c:
        return bytes([len(data)]) + data
    if len(data) <= 0xff:
        return b"\x4c" + bytes([len(data)]) + data
    return b"\x4d" + len(data).to_bytes(2, "little") + data


class Inbox:
    """The reusable deposit address (d-inbox.sil), compiled by the official
    silverc for each lineage id it is asked about."""

    def __init__(self):
        self._compiled = {}

    def compiled(self, lineage: bytes):
        lineage = as_bytes(lineage)
        if lineage not in self._compiled:
            ctor = json.dumps([{"kind": "bytes", "value": list(lineage)}])
            path = HERE / "results" / "inbox.ctor.json"
            path.parent.mkdir(exist_ok=True)
            path.write_text(ctor)
            done = subprocess.run([str(SILVERC), str(INBOX_SOURCE), "--constructor-args", str(path), "-c"],
                                  capture_output=True, text=True, check=True)
            path.unlink()
            contract = next(iter(json.loads(done.stdout)["contracts"].values()))
            redeem = bytes(contract["compiled"]["bytecode"])
            tag = bytes.fromhex(contract["entries"]["sweep"]["dispatch_tag"])
            self._compiled[lineage] = (redeem, push(tag) + push(redeem))
        return self._compiled[lineage]

    def redeem(self, lineage) -> bytes:
        return self.compiled(lineage)[0]

    def script_hex(self, lineage) -> str:
        return baseline.p2sh_script(self.redeem(lineage)).hex()


def inbox_input(inbox: Inbox, outpoint, value, lineage, covenant=None):
    """A deposit at lineage's inbox address, spent through its sweep entry."""
    raw = foreign_input(outpoint, value, inbox.script_hex(lineage), covenant)
    raw["signature_script_hex"] = inbox.compiled(lineage)[1].hex()
    raw["inbox_lineage"] = hx(lineage)
    return raw


def covenant_id(txid: str, index: int, outputs) -> str:
    """Official covenant id of a genesis at outpoint (txid, index) for the
    authorized outputs [(output index, output dict)]."""
    request = {"txid": txid, "index": index,
               "outputs": [{"index": i, "value": o["value"], "script_hex": o["script_hex"]} for i, o in outputs]}
    done = subprocess.run([str(DVAULT), "covid"], input=json.dumps(request), capture_output=True, text=True, check=True)
    return done.stdout.strip()


# ------------------------------------------------------------ tx construction

def d_input(outpoint, value, root, lineage, entry="sweep", covenant=None):
    txid, index = outpoint
    raw = {"prev_txid": txid, "prev_index": index, "sequence": 0, "utxo_value": value,
           "constructor_args": [hx(root), hx(lineage)], "d_entry": entry, "d_args": []}
    if covenant:
        raw["covenant_id"] = covenant
    return raw


def foreign_input(outpoint, value, script_hex="51", covenant=None):
    txid, index = outpoint
    raw = {"prev_txid": txid, "prev_index": index, "sequence": 0, "utxo_value": value, "utxo_script_hex": script_hex}
    if covenant:
        raw["covenant_id"] = covenant
    return raw


def output(value, script_hex, covenant=None, authorizing_input=0):
    raw = {"value": value, "script_hex": script_hex}
    if covenant:
        raw["covenant_id"] = covenant
        raw["authorizing_input"] = authorizing_input
    return raw


def transaction(inputs, outputs):
    return {"version": 1, "lock_time": 0, "active_input_index": 0, "inputs": inputs, "outputs": outputs}


def digest(tx, template: Template, active: int) -> bytes:
    """TX-DIGEST-FORMAT v1 of `tx` as input `active` builds it (baseline oracle)."""
    view = json.loads(json.dumps(tx))
    view["active_input_index"] = active
    for raw in view["inputs"]:
        if "constructor_args" in raw:
            root, lineage = (bytes.fromhex(a[2:]) for a in raw["constructor_args"])
            raw["utxo_script_hex"] = template.script_hex(root, lineage)
    return baseline.tx_digest(view, b"")


def set_spend(tx, index: int, witness, next_root: bytes):
    """Input `index` takes the spend entry with this witness."""
    raw = tx["inputs"][index]
    raw["d_entry"] = "spend"
    raw["d_args"] = [hx(witness[0]), hx(witness[1]), hx(next_root)]


def sign_spend(tx, index: int, key: Key, next_root: bytes, template: Template):
    witness = key.sign(digest(tx, template, index))
    set_spend(tx, index, witness, next_root)
    return witness
