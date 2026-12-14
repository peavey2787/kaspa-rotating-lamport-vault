"""Simulated Kaspa network for lifecycle tests: a UTXO set, a mempool and a
script-history index (what a node with --utxoindex serves to wallets).

Admission takes the engine verdict, masses, minimum fee and transaction id
from vault-exec (the official Kaspa code). This module only does the
bookkeeping: outpoint existence, double spends, confirmation.
"""
import hashlib

MEMPOOL_MASS_LIMITS = {"compute": 500_000, "transient": 1_000_000, "storage": 500_000}  # MAINNET_PARAMS


class Rejected(Exception):
    """The network would not accept this transaction."""


def outpoint(txid: str, index: int):
    return (txid, index)


class Network:
    def __init__(self):
        self.utxos = {}      # (txid, index) -> {"value", "script_hex"}
        self.mempool = {}    # txid -> case (with "result")
        self.history = set()  # script_hex that ever received an output
        self._funding = 0

    def fund(self, script_hex: str, value: int):
        """An external payment into `script_hex` (synthetic funding txid)."""
        self._funding += 1
        txid = hashlib.sha256(b"external-funding/" + self._funding.to_bytes(4, "big")).hexdigest()
        self._add_output(txid, 0, value, script_hex)
        return outpoint(txid, 0)

    def submit(self, case, result) -> str:
        if not result["ok"]:
            raise Rejected(f"script validation failed: {result['error']}")
        if result["fee_paid"] < result["minimum_fee"]:
            raise Rejected(f"fee {result['fee_paid']} below minimum {result['minimum_fee']}")
        for dimension, limit in MEMPOOL_MASS_LIMITS.items():
            if result[f"{dimension}_mass"] > limit:
                raise Rejected(f"{dimension} mass {result[f'{dimension}_mass']} exceeds {limit}")
        for tx_input in case["tx"]["inputs"]:
            point = outpoint(tx_input["prev_txid"], tx_input["prev_index"])
            if point not in self.utxos:
                raise Rejected(f"input {point} is not an unspent output")
            if self.pending_spend(point) is not None:
                raise Rejected(f"input {point} is already spent by a mempool transaction")
        self.mempool[result["txid"]] = dict(case, result=result)
        return result["txid"]

    def pending_spend(self, point):
        for case in self.mempool.values():
            if any(outpoint(i["prev_txid"], i["prev_index"]) == point for i in case["tx"]["inputs"]):
                return case
        return None

    def confirm(self) -> None:
        for txid, case in self.mempool.items():
            for tx_input in case["tx"]["inputs"]:
                del self.utxos[outpoint(tx_input["prev_txid"], tx_input["prev_index"])]
            for index, output in enumerate(case["tx"]["outputs"]):
                self._add_output(txid, index, output["value"], output["script_hex"])
        self.mempool.clear()

    def evict_mempool(self) -> None:
        """Mempool expiry: unconfirmed transactions are forgotten (but stay valid)."""
        self.mempool.clear()

    def unspent_at(self, script_hex: str):
        return sorted((point, entry["value"]) for point, entry in self.utxos.items() if entry["script_hex"] == script_hex)

    def _add_output(self, txid: str, index: int, value: int, script_hex: str) -> None:
        self.utxos[outpoint(txid, index)] = {"value": value, "script_hex": script_hex}
        self.history.add(script_hex)
