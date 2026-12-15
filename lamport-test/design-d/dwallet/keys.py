"""Lamport keys and vault scripts of one master seed (v5 derivation:
HMAC-SHA256 over the seed, account and generation; wallet/v5_keys.py)."""
from . import paths  # noqa: F401
import d_model as m  # noqa: E402
import v5_keys  # noqa: E402


class VaultKeys:
    def __init__(self, seed: bytes):
        self.seed = seed
        self.template = m.Template()
        self._keys = {}

    def key(self, account: int, generation: int) -> v5_keys.GenerationKey:
        if (account, generation) not in self._keys:
            self._keys[(account, generation)] = v5_keys.GenerationKey(self.seed, account, generation)
        return self._keys[(account, generation)]

    def root(self, account: int, generation: int) -> bytes:
        return self.key(account, generation).root

    def script(self, account: int, generation: int, lineage: bytes) -> str:
        return self.template.script_hex(self.root(account, generation), lineage)

    def digest(self, tx, index: int = 0) -> bytes:
        return m.digest(tx, self.template, index)
