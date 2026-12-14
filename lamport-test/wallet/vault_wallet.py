"""Recoverable v5 Lamport vault wallet (lifecycle reference implementation).

One account is a chain of generations g = 0, 1, 2, ...; generation g's vault
is locked to root(g) and every spend moves the balance to root(g + 1). Keys
come from the master recovery seed (v5_keys), every signature goes through
the write-ahead signing log (signing_log), and every transaction is checked
with the official engine and mass calculator before it is released
(engine / vault-exec). See WALLET.md for the rules this enforces.
"""
from dataclasses import dataclass

import engine
from signing_log import KeyReuseError
from v5_keys import GenerationKey
from vault_contract import MAX_FEE

FEE_MARGIN_PERCENT = 10        # fee = minimum relay fee + 10 %, rounded up
FEE_ROUNDING = 1_000           # sompi
PLACEHOLDER = "0x" + "00" * 8192
SCAN_LIMIT = 10_000            # generations examined by recovery


class WalletError(Exception):
    """The wallet refuses an operation without signing anything."""


@dataclass
class VaultState:
    generation: int
    outpoint: tuple
    value: int


class VaultWallet:
    def __init__(self, seed: bytes, account: int, contract, log, network):
        self.seed = seed
        self.account = account
        self.contract = contract
        self.log = log
        self.network = network
        self._keys = {}

    # ------------------------------------------------------------ addresses

    def key(self, generation: int) -> GenerationKey:
        if generation not in self._keys:
            self._keys[generation] = GenerationKey(self.seed, self.account, generation)
        return self._keys[generation]

    def vault_script(self, generation: int) -> str:
        return self.contract.script_hex(self.key(generation).root)

    def funding_script(self) -> str:
        """Initial vault creation: generation 0, refused once it has been used."""
        if self.vault_script(0) in self.network.history:
            raise WalletError("generation 0 is already funded; a vault address receives exactly once")
        return self.vault_script(0)

    # --------------------------------------------------------------- state

    def _last_used_generation(self) -> int:
        """Generation g + 1 receives funds only when g is spent, so the chain's
        used generations are contiguous from 0; the last one is live."""
        last = -1
        while last + 1 < SCAN_LIMIT and self.vault_script(last + 1) in self.network.history:
            last += 1
        if last < 0:
            raise WalletError("no funded vault generation found")
        return last

    def locate(self) -> VaultState:
        generation = self._last_used_generation()
        unspent = self.network.unspent_at(self.vault_script(generation))
        if not unspent:
            raise WalletError(f"live generation {generation} holds no funds")
        return self._single(generation, unspent)

    def stranded(self):
        """Outputs paid to already-used generations: their one-time key has
        signed (or may have signed), so the wallet never spends them."""
        return [(generation, point, value)
                for generation in range(self._last_used_generation())
                for point, value in self.network.unspent_at(self.vault_script(generation))]

    def _single(self, generation: int, unspent) -> VaultState:
        if len(unspent) > 1:
            raise WalletError(
                f"generation {generation} holds {len(unspent)} outputs; its one-time key can spend only one, "
                "so the wallet will not choose silently (see WALLET.md, stranded deposits)")
        point, value = unspent[0]
        return VaultState(generation, point, value)

    # ------------------------------------------------------------- spending

    def spend(self, payment_script: str = None, payment_value: int = 0) -> dict:
        """Rotate (no payment) or pay out, moving the rest to the next generation."""
        state = self.locate()
        if self.log.record(self.account, state.generation) is not None:
            raise KeyReuseError(f"generation {state.generation} already signed; use rebroadcast()")
        tx = self._build(state, payment_script, payment_value)
        return self._sign_and_submit(state.generation, tx)

    def rebroadcast(self) -> dict:
        """Resubmit the generation's committed transaction: identical digest, identical signature."""
        state = self.locate()
        record = self.log.record(self.account, state.generation)
        if record is None or record["tx"] is None:
            raise WalletError(f"generation {state.generation} has no committed transaction to rebroadcast")
        return self._sign_and_submit(state.generation, record["tx"])

    def _build(self, state: VaultState, payment_script, payment_value: int):
        outputs = [{"value": 0, "script_hex": self.vault_script(state.generation + 1)}]
        if payment_script is not None:
            if payment_value <= 0:
                raise WalletError("payment value must be positive")
            outputs.append({"value": payment_value, "script_hex": payment_script})
        tx = {"version": 1, "lock_time": 0, "active_input_index": 0,
              "inputs": [{"prev_txid": state.outpoint[0], "prev_index": state.outpoint[1],
                          "sequence": 0, "utxo_value": state.value}],
              "outputs": outputs}
        outputs[0]["value"] = state.value - payment_value  # provisional: the fee is not yet known
        if outputs[0]["value"] <= 0:
            raise WalletError("balance does not cover payment and fee")
        outputs[0]["value"] -= self._fee(state.generation, tx)
        if outputs[0]["value"] <= 0:
            raise WalletError("balance does not cover payment and fee")
        self._check_limits(self._preflight(state.generation, tx))
        return tx

    def _fee(self, generation: int, tx) -> int:
        """Size, and so the minimum fee, does not depend on output values."""
        minimum = self._preflight(generation, tx)["minimum_fee"]
        fee = -(-minimum * (100 + FEE_MARGIN_PERCENT) // 100 // FEE_ROUNDING) * FEE_ROUNDING
        if fee > MAX_FEE:
            raise WalletError(f"required fee {fee} exceeds the contract's MAX_FEE {MAX_FEE}")
        return fee

    def _preflight(self, generation: int, tx) -> dict:
        case = self._case(generation, tx, (PLACEHOLDER, PLACEHOLDER))
        return engine.run(self.contract.artifact_path, "preflight", case)

    @staticmethod
    def _check_limits(preflight) -> None:
        if not preflight["within_mass_limits"]:
            raise WalletError(f"transaction exceeds a block mass limit: {preflight}")

    def _sign_and_submit(self, generation: int, tx) -> dict:
        key = self.key(generation)
        digest = self.contract.digest(tx, key.root)
        self.log.authorize(self.account, generation, digest, tx)  # durable before any signature exists
        signature, opposite = key.sign(digest)
        if not key.verify(digest, signature, opposite):
            raise WalletError("self-check of the Lamport witness failed")
        case = self._case(generation, tx, ("0x" + signature.hex(), "0x" + opposite.hex()))
        result = engine.run(self.contract.artifact_path, "execute", case)
        self.network.submit(case, result)
        return dict(case, result=result, generation=generation, digest=digest.hex())

    def _case(self, generation: int, tx, witness) -> dict:
        return {"name": f"account_{self.account}_generation_{generation}",
                "function": "spend",
                "constructor_args": ["0x" + self.key(generation).root.hex()],
                "args": [*witness, "0x" + self.key(generation + 1).root.hex()],
                "tx": tx,
                "expect": "pass"}

    # ------------------------------------------------------------- recovery

    def recover(self) -> VaultState:
        """Seed-only restore: retire every spent generation and adopt a pending
        mempool spend of the live one, so neither can ever sign again."""
        state = self.locate()
        for generation in range(state.generation):
            self.log.retire(self.account, generation, "spent before recovery")
        pending = self.network.pending_spend(state.outpoint)
        if pending is not None:
            tx = pending["tx"]
            self.log.authorize(self.account, state.generation, self.contract.digest(tx, self.key(state.generation).root), tx)
        return state
