"""One-time signature schemes for the fee study (oracle side, Python).

Each scheme exposes: root, next_root, sign(digest) -> witness list,
verify(digest, witness) -> bool, tampered(witness) -> [(name, witness)].
Keys are deterministic disposable test keys; never use them for funds.
"""
import importlib.util
from pathlib import Path

HERE = Path(__file__).resolve().parent
_spec = importlib.util.spec_from_file_location("baseline", HERE.parent / "generate_lamport_reconstructed_test.py")
baseline = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(baseline)

sha = baseline.sha
flip = baseline.flip_byte


def hash_list_root(leaves, per_chunk: int) -> bytes:
    """Two-level hash list: SHA256 over each chunk of leaves, then over the chunk roots."""
    chunks = [leaves[i:i + per_chunk] for i in range(0, len(leaves), per_chunk)]
    return sha(b"".join(sha(b"".join(chunk)) for chunk in chunks))


def lamport_leaves(digest: bytes, signature: bytes, opposite: bytes, bits: int):
    """Public hashes P'[i][b] in (i, b) order rebuilt from a witness
    (V5-KEY-FORMAT.md section 6, step 2)."""
    leaves = []
    for i in range(bits):
        chosen = sha(signature[32 * i:32 * i + 32])
        other = opposite[32 * i:32 * i + 32]
        leaves.extend((chosen, other) if baseline.message_bit(digest, i) == 0 else (other, chosen))
    return leaves


class Lamport:
    """Lamport OTS over the first `bits` bits of the digest, keys and leaf
    order identical to the baseline (bits=256 reproduces the baseline root)."""

    def __init__(self, bits: int = 256, commitment: str = "merkle"):
        self.bits = bits
        self.commitment = commitment
        self.secrets = baseline.lamport_keypair(baseline.SEED)[:bits]
        self.root = self._commit([sha(s) for pair in self.secrets for s in pair])
        next_secrets = baseline.lamport_keypair(baseline.NEXT_SEED)[:bits]
        self.next_root = self._commit([sha(s) for pair in next_secrets for s in pair])

    def _commit(self, leaves) -> bytes:
        if self.commitment == "merkle":
            return baseline.merkle_root(leaves)
        return hash_list_root(leaves, per_chunk=32)  # 16 bits = 32 ordered leaves per chunk

    def sign(self, digest: bytes):
        return list(baseline.lamport_sign(self.secrets, digest))

    def verify(self, digest: bytes, witness) -> bool:
        signature, opposite = witness
        if len(signature) != 32 * self.bits or len(opposite) != 32 * self.bits:
            return False
        return self._commit(lamport_leaves(digest, signature, opposite, self.bits)) == self.root

    def tampered(self, witness):
        signature, opposite = witness
        return [("lamport_secret", [flip(signature, 0), opposite]),
                ("opposite_hash", [signature, flip(opposite, len(opposite) - 1)])]


class Winternitz:
    """WOTS+-style W-OTS over a 256-bit digest (oracle twin of
    variants/w1-winternitz16 and w2-winternitz4). Witness = [signature, publicSeed].
    w=16: 64 + 3 checksum digits; w=4: 128 + 5 checksum digits."""

    def __init__(self, w: int):
        self.W = w
        self.BITS = w.bit_length() - 1
        self.MSG_DIGITS = 256 // self.BITS
        self.CHECK_DIGITS = 3 if w == 16 else 5
        self.CHAINS = self.MSG_DIGITS + self.CHECK_DIGITS
        self.public_seed, self.secrets = self._key(baseline.SEED)
        self.root = self._root(self.public_seed, self.secrets)
        self.next_root = self._root(*self._key(baseline.NEXT_SEED))

    def _key(self, seed: bytes):
        secrets = [sha(seed + b"/wots/sk/" + i.to_bytes(2, "little")) for i in range(self.CHAINS)]
        return sha(seed + b"/wots/public-seed"), secrets

    def _chain(self, public_seed: bytes, x: bytes, chain: int, start: int, end: int) -> bytes:
        for step in range(start, end):
            x = sha(public_seed + (chain * self.W + step).to_bytes(2, "little") + x)
        return x

    def _base_w(self, value: int, count: int):
        """Big-endian base-w digits of value."""
        return [(value >> (self.BITS * (count - 1 - i))) & (self.W - 1) for i in range(count)]

    def digits(self, digest: bytes):
        message = self._base_w(int.from_bytes(digest, "big"), self.MSG_DIGITS)
        checksum = sum(self.W - 1 - d for d in message)
        return message + self._base_w(checksum, self.CHECK_DIGITS)

    def _root(self, public_seed: bytes, secrets) -> bytes:
        ends = [self._chain(public_seed, sk, i, 0, self.W - 1) for i, sk in enumerate(secrets)]
        return sha(public_seed + b"".join(ends))

    def sign(self, digest: bytes):
        chunks = [self._chain(self.public_seed, sk, i, 0, d)
                  for i, (sk, d) in enumerate(zip(self.secrets, self.digits(digest)))]
        return [b"".join(chunks), self.public_seed]

    def verify(self, digest: bytes, witness) -> bool:
        signature, public_seed = witness
        if len(signature) != 32 * self.CHAINS or len(public_seed) != 32:
            return False
        ends = [self._chain(public_seed, signature[32 * i:32 * i + 32], i, d, self.W - 1)
                for i, d in enumerate(self.digits(digest))]
        return sha(public_seed + b"".join(ends)) == self.root

    def tampered(self, witness):
        signature, public_seed = witness
        return [("first_chain", [flip(signature, 0), public_seed]),
                ("checksum_chain", [flip(signature, len(signature) - 1), public_seed]),
                ("public_seed", [signature, flip(public_seed, 0)])]


SCHEMES = {
    "v1-chunked": lambda: Lamport(256),
    "v2-chunked-split": lambda: Lamport(256),
    "v3-chunked-divbit": lambda: Lamport(256),
    "v4-lamport-hashlist": lambda: Lamport(256, commitment="hashlist"),
    "v5-lamport-hashlist-lean": lambda: Lamport(256, commitment="hashlist"),
    "v6-lamport-hashlist-branchless": lambda: Lamport(256, commitment="hashlist"),
    "r1-lamport-128bit": lambda: Lamport(128, commitment="hashlist"),
    "w1-winternitz16": lambda: Winternitz(16),
    "w2-winternitz4": lambda: Winternitz(4),
}


def for_variant(variant: str):
    return SCHEMES[variant]()
