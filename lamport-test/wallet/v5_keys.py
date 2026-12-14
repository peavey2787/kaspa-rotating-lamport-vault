"""Deterministic v5 Lamport keys from a master recovery seed.

Normative specification: ../fee-study/V5-KEY-FORMAT.md section 2.2 (wallet
derivation) for the secrets, sections 3-5 for public key, root and witness.
The root and signature functions are the study oracle's (schemes.py,
generate_lamport_reconstructed_test.py), so the wallet signs with exactly the
code the security suite checks.
"""
import hashlib
import hmac

import study

schemes = study.load("schemes")
baseline = schemes.baseline

SECRET_LABEL = b"KaspaLamportVault/v5/secret"
MIN_SEED_BYTES = 32
MAX_ACCOUNT = 2**32 - 1
MAX_GENERATION = 2**32 - 1
BITS = 256
LEAVES_PER_CHUNK = 32  # 16 bits x 2 branches


def check_seed(seed: bytes) -> None:
    if not isinstance(seed, bytes) or len(seed) < MIN_SEED_BYTES:
        raise ValueError(f"master seed must be at least {MIN_SEED_BYTES} bytes")


def secret(seed: bytes, account: int, generation: int, bit: int, branch: int) -> bytes:
    """s[g][i][b] = HMAC-SHA256(seed, label || u32be(account) || u32be(g) || u16be(i) || u8(b))."""
    message = (SECRET_LABEL + account.to_bytes(4, "big") + generation.to_bytes(4, "big")
               + bit.to_bytes(2, "big") + bytes([branch]))
    return hmac.new(seed, message, hashlib.sha256).digest()


def root_of(secrets) -> bytes:
    """Section 4 root over P[i][b] = SHA256(s[i][b]) in (i, b) order."""
    return schemes.hash_list_root([baseline.sha(s) for pair in secrets for s in pair], LEAVES_PER_CHUNK)


class GenerationKey:
    """One generation's one-time key. Signing goes through the wallet's
    signing log; this class itself enforces nothing."""

    def __init__(self, seed: bytes, account: int, generation: int):
        check_seed(seed)
        if not 0 <= account <= MAX_ACCOUNT or not 0 <= generation <= MAX_GENERATION:
            raise ValueError("account and generation must fit in u32")
        self.account = account
        self.generation = generation
        self._secrets = [(secret(seed, account, generation, i, 0), secret(seed, account, generation, i, 1))
                         for i in range(BITS)]
        self.root = root_of(self._secrets)

    def sign(self, digest: bytes):
        """Section 5 witness (signature, oppositeHashes) for a 32-byte digest."""
        return baseline.lamport_sign(self._secrets, digest)

    def verify(self, digest: bytes, signature: bytes, opposite: bytes) -> bool:
        if len(signature) != 32 * BITS or len(opposite) != 32 * BITS:
            return False
        leaves = schemes.lamport_leaves(digest, signature, opposite, BITS)
        return schemes.hash_list_root(leaves, LEAVES_PER_CHUNK) == self.root
