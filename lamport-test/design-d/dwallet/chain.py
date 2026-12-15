"""What the wallet needs from a node, served by net/dnet (testnet-10).

Every answer comes from whichever public node the resolver picks: the wallet
cross-checks it against its own journal (vault.py, continuity) instead of
trusting it, but a seed-only recovery has nothing to check against."""
from .dnet_cli import dnet, submit_record


class ChainError(Exception):
    """The node could not answer."""


def _answer(reply: dict) -> dict:
    if "error" in reply:
        raise ChainError(reply["error"])
    return reply


class DnetChain:
    def unspent(self, scripts):
        """(virtual DAA score, UTXO-index entries locked to `scripts`)."""
        reply = _answer(dnet("utxos", *scripts))
        return reply["virtual_daa_score"], reply["utxos"]

    def spenders(self, script: str):
        """Mempool transactions spending outputs locked to `script`."""
        return _answer(dnet("spenders", script))["spenders"]

    def preflight(self, tx) -> dict:
        """Official engine verdicts, txid and mass, offline."""
        return _answer(submit_record("preflight", tx, dry_run=True))

    def submit(self, tx) -> dict:
        return _answer(submit_record("vault spend", tx, dry_run=False))
