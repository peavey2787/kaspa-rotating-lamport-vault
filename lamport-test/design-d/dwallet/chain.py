"""What the wallet needs from a node, served by net/dnet (testnet-10).

Every answer comes from one node: the one at `rpc_url`, or else whichever
public node the resolver picks. The wallet cross-checks it against its own
journal (vault.py, continuity) instead of trusting it, and finality needs the
same evidence from every configured node (finality.py), but a seed-only
recovery has nothing to check against."""
from .dnet_cli import dnet, submit_record


class ChainError(Exception):
    """The node could not answer."""


def _answer(reply: dict) -> dict:
    if "error" in reply:
        raise ChainError(reply["error"])
    return reply


class DnetChain:
    network = "testnet-10"

    def __init__(self, rpc_url=None):
        self.rpc_url = rpc_url

    def unspent(self, scripts):
        """UTXO-index entries locked to `scripts`."""
        return _answer(dnet("utxos", *scripts, rpc_url=self.rpc_url))["utxos"]

    def evidence(self, scripts):
        """Rule E evidence: server identity, pruning-point DAA score, then the entries."""
        return _answer(dnet("evidence", *scripts, rpc_url=self.rpc_url))

    def spenders(self, script: str):
        """Mempool transactions spending outputs locked to `script`."""
        return _answer(dnet("spenders", script, rpc_url=self.rpc_url))["spenders"]

    def preflight(self, tx) -> dict:
        """Official engine verdicts, txid and mass, offline."""
        return _answer(submit_record("preflight", tx, dry_run=True))

    def submit(self, tx) -> dict:
        return _answer(submit_record("vault spend", tx, dry_run=False))
