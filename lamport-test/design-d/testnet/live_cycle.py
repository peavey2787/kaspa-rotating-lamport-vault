"""Live rule-E cycle for the Design D wallet (experimental, TESTNET ONLY).

    python -I -B live_cycle.py [ws://own-node:17210]

Drives dwallet/vault.py, the user-facing wallet, through one full cycle on
testnet-10, checking finality on two nodes: your own node (the chain) and a
public resolver node (the witness).

1. The funder pays A0; the wallet bootstraps the vault (S-A, S-B).
2. The vault rotates once, so generation 2 becomes an earlier bound address.
3. The funder deposits to that address.
4. Sweeping it at once must be refused by rule E (not final).
5. Every POLL seconds, settle() is tried until the live output (generation
   3) is final on both nodes (about 30-42 h); it then rolls off generations
   0-2 for good.
6. The deposit, made minutes after that output, is final about as soon: the
   wallet then sweeps it.

Resumable: completed steps are kept in state/live-chain.json. Every node
answer goes to results/testnet-log.jsonl (txids and verdicts only, no secrets).
"""
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tn_wallet import KAS, NONE, STATE, Wallet, dnet, log_event  # noqa: E402
from dwallet.chain import ChainError, DnetChain  # noqa: E402
from dwallet.finality import NotFinalError  # noqa: E402
from dwallet.vault import DesignDVault, VaultError  # noqa: E402

ACCOUNT = 1
A0_VALUE = 3 * KAS
DEPOSIT = 1 * KAS
POLL = 600
OWN_NODE = sys.argv[1] if len(sys.argv) > 1 else "ws://127.0.0.1:17210"
JOURNAL = STATE / "live-vault-journal.jsonl"


def accepted(answer: dict) -> str:
    """The node's txid, or an error naming the refusal."""
    node = answer.get("node", {})
    if not node.get("accepted"):
        raise RuntimeError(f"node refused the transaction: {answer}")
    return node["txid"]


def wait_live(vault: DesignDVault, g: int, timeout=600) -> dict:
    """Polls until the live generation reaches g on the chain node."""
    deadline = time.time() + timeout
    while time.time() < deadline:
        try:
            live = vault.locate(start=g)
            if live["g"] == g:
                return live
        except (VaultError, ChainError):
            pass
        time.sleep(5)
    raise TimeoutError(f"generation {g} not live within {timeout}s")


def poll_until(attempt):
    """Retry while rule E says not final, or while the node is briefly out of sync."""
    while True:
        try:
            result = attempt()
            if result is not None:
                return result
            reason = "live output not final yet"
        except NotFinalError as wait:
            reason = f"not final yet: {str(wait)[:160]}"
        except ChainError as error:
            if "synced false" not in str(error):
                raise
            reason = "node not synced, retrying"
        print(f"[{time.strftime('%H:%M:%S')}] {reason}", flush=True)
        time.sleep(POLL)


class LiveCycle:
    def __init__(self):
        self.w = Wallet("live-")
        self.chain = DnetChain(OWN_NODE)
        self.witnesses = [DnetChain()]

    def once(self, name, action):
        """Runs `action` unless step `name` already completed; returns its record."""
        done = self.w.step(name)
        if done is None:
            done = action()
            self.w.done(name, done)
            log_event("live-cycle", {"step": name, **done})
        return done

    def vault(self) -> DesignDVault:
        lineage = self.w.step("bootstrap")["C"]
        return DesignDVault.open(self.w.keys, ACCOUNT, lineage, JOURNAL, self.chain, self.witnesses)

    def fund_a0(self):
        script = self.w.keys.script(ACCOUNT, 0, NONE)
        return {"txid": self.w.fund([(script, A0_VALUE)], "live A0"), "index": 0, "value": A0_VALUE}

    def bootstrap(self):
        vault, answers = DesignDVault.bootstrap(self.w.keys, ACCOUNT, self.w.step("a0"), JOURNAL, self.chain)
        return {"C": vault.C, "txids": [accepted(a) for a in answers]}

    def rotate(self):
        vault = self.vault()
        wait_live(vault, 2)
        return {"txid": accepted(vault.spend()), "generation": 2}

    def deposit(self):
        wait_live(self.vault(), 3)
        script = self.vault().script(2)
        txid = self.w.fund([(script, DEPOSIT)], "live deposit to generation 2")
        return {"txid": txid, "index": 0, "g": 2, "value": DEPOSIT}

    def early_sweep_refused(self):
        try:
            self.vault().spend(deposits=[self.w.step("deposit")])
        except NotFinalError as refusal:
            return {"refused": True, "reason": str(refusal)}
        raise RuntimeError("rule E let a fresh deposit be swept: the finality check failed")

    def sweep_when_final(self):
        started = time.time()
        answer = poll_until(lambda: self.vault().spend(deposits=[self.w.step("deposit")]))
        return {"txid": accepted(answer), "waited_hours": round((time.time() - started) / 3600, 2)}

    def settle_when_final(self):
        started, vault = time.time(), self.vault()
        poll_until(lambda: vault.settle() or None)
        return {"settled_through_generation": 2, "waited_hours": round((time.time() - started) / 3600, 2)}

    def run(self):
        print(f"funder: {dnet('funder', STATE / 'funder.key')['address']}; own node: {OWN_NODE}", flush=True)
        for name, action in [("a0", self.fund_a0), ("bootstrap", self.bootstrap), ("rotate", self.rotate),
                             ("deposit", self.deposit), ("early-sweep-refused", self.early_sweep_refused),
                             ("settle", self.settle_when_final), ("sweep", self.sweep_when_final)]:
            print(f"== {name}: {self.once(name, action)}", flush=True)
        log_event("live-cycle", {"step": "complete"})


if __name__ == "__main__":
    LiveCycle().run()
