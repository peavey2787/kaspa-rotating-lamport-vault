"""Design D vault wallet (EXPERIMENTAL, TESTNET ONLY).

Keys: seed (secret) + account. Public descriptor: the lineage id C.
Key-use safety: the rolling pending journal (journal.py).

  * Live generation = the one UTXO carrying C (contract rules X2/X3 and
    consensus keep exactly one; ADVERSARIAL-TESTS.md). It must continue the
    journal: its outpoint is (txid of the journal's previous generation, 0).
    A node that shows anything else is refused, so a stale or lying node
    cannot steer a key into a second signature.
  * Transactions are deterministic (builder.py); a pending generation can
    only re-sign the identical digest, and a signed one is only rebroadcast.
  * No key signs over an output a node could still undo (R7, finality.py
    rule E): every swept deposit must be below the pruning point on every
    configured node, and entries settle (roll off) only once the live output
    is, too. A deposit reorganized out after its sweep was signed would
    otherwise leave the live key unable to sign anything else.
  * A spent bound key (generation >= 2) has no remaining spending power
    (d_scenarios L1/L2); keys 0 and 1 do (L3-L5), and stay refused by the
    journal's settled mark.
  * Only the vault's own inputs pay fees: Schnorr (the funder) is needed
    once, to fund A0.
"""
import time
from pathlib import Path

from . import builder
from .finality import NotFinalError, require_final, unique_points
from .journal import JournalCorruptError, KeyReuseError, PendingJournal

NONE = builder.NONE
SCAN_BATCH = 32
SCAN_LIMIT = 4096
RELEASE_STATEMENT = "No transaction signed by this generation exists outside this wallet."


class VaultError(Exception):
    """The wallet refuses to act on this state."""


class DesignDVault:
    def __init__(self, keys, account: int, lineage: str, journal, chain, witnesses=()):
        """`witnesses`: further independent nodes (DnetChain(rpc_url)) that must
        agree before an output counts as final."""
        self.keys, self.account, self.C = keys, account, lineage
        self.journal, self.chain, self.witnesses = journal, chain, tuple(witnesses)

    # ------------------------------------------------------------ creation
    @classmethod
    def open(cls, keys, account, lineage, journal_path, chain, witnesses=()):
        """Raises JournalMissingError / JournalCorruptError: use recover()."""
        return cls(keys, account, lineage, PendingJournal.open(journal_path), chain, witnesses)

    @classmethod
    def bootstrap(cls, keys, account, a0, journal_path, chain):
        """S-A then S-B (chained) from the funded A0 {txid, index, value}.
        Returns the vault and both node answers; the vault's lineage is C."""
        journal = PendingJournal.create(journal_path)
        sa = builder.priced(lambda fee: builder.genesis_tx(keys, account, a0, fee), chain.preflight)
        vault = cls(keys, account, sa["outputs"][0]["covenant_id"], journal, chain)
        first = vault._sign_and_submit(0, sa)
        live = {"g": 1, "txid": first["local_txid"], "index": 0, "value": sa["outputs"][0]["value"],
                "lineage": NONE, "C": vault.C}
        sb = builder.priced(lambda fee: builder.spend_tx(keys, account, live, (), fee), chain.preflight)
        return vault, [first, vault._sign_and_submit(1, sb)]

    @classmethod
    def recover(cls, keys, account, lineage, journal_path, chain):
        """Seed-only restore after the journal was lost or damaged: settle every
        spent generation and quarantine the live one, which may have signed a
        transaction this device no longer knows about."""
        path = Path(journal_path)
        _archive_if_corrupt(path)
        vault = cls(keys, account, lineage, None, chain)
        live = vault.locate(start=1)
        spenders = vault._spenders(live)
        settled = {account: {"generation": live["g"] - 1, "txid": live["txid"],
                             "reason": "recovered from the UTXO set"}}
        reason = "seed-only recovery: this generation may have signed an unknown transaction"
        vault.journal = PendingJournal.create(path, settled=settled,
                                              quarantined={(account, live["g"]): {"reason": reason,
                                                                                  "spenders": spenders}})
        return vault, {"live": live, "mempool_spenders": spenders}

    # ------------------------------------------------------------ chain view
    def script(self, g: int) -> str:
        return self.keys.script(self.account, g, NONE if g == 1 else bytes.fromhex(self.C))

    def locate(self, start=None):
        """The live generation: the single UTXO carrying C, scanning upward."""
        first = self.journal.high_water(self.account) + 1 if start is None else start
        for low in range(max(first, 1), SCAN_LIMIT, SCAN_BATCH):
            scripts = {self.script(g): g for g in range(low, low + SCAN_BATCH)}
            hits = [u for u in self.chain.unspent(list(scripts)) if u.get("covenant_id") == self.C]
            if hits:
                return self._single(hits, scripts)
        raise VaultError(f"no UTXO carrying lineage {self.C} from generation {first} on")

    def _single(self, hits, scripts):
        if len(hits) != 1:
            raise VaultError(f"{len(hits)} UTXOs carry the lineage: the one-continuation invariant is broken")
        u = hits[0]
        g = scripts[u["script_hex"]]
        return {"g": g, "txid": u["txid"], "index": u["index"], "value": u["value"],
                "lineage": NONE if g == 1 else bytes.fromhex(self.C), "C": self.C}

    def live(self):
        """locate(), refused unless it continues what the journal knows."""
        live = self.locate()
        if live["index"] != 0 or live["txid"] not in self._expected_txids(live["g"] - 1):
            raise VaultError(f"live generation {live['g']} at {live['txid']}:{live['index']} does not continue "
                             "the journal: stale or dishonest node, or a spend from elsewhere (run recover)")
        return live

    def _expected_txids(self, previous: int):
        entry = self.journal.record(self.account, previous) or {}
        settled = self.journal.settled.get(self.account, {})
        quarantine = self.journal.quarantined.get((self.account, previous), {})
        expected = {entry.get("txid")} | set(quarantine.get("spenders", ()))
        if settled.get("generation") == previous:
            expected.add(settled["txid"])
        return expected - {None}

    def nodes(self):
        return (self.chain, *self.witnesses)

    def _pending_inputs(self, live_g: int):
        """Outpoints spent by this account's pending transactions of other
        generations (the live one's own entry is held to one digest by the journal)."""
        return {(i["prev_txid"], i["prev_index"]) for (a, g), e in self.journal.pending.items()
                if a == self.account and g != live_g for i in (e["signed"] or e["tx"])["inputs"]}

    def _spenders(self, live):
        point = f"{live['txid']}:{live['index']}"
        return [s["txid"] for s in self.chain.spenders(self.script(live["g"])) if point in s["spends"]]

    # ------------------------------------------------------------ operations
    def spend(self, deposits=(), payment=None):
        """Rotate (no payment) or pay (script_hex, value); sweeps `deposits`
        [{txid, index, g, value}] sent to earlier bound addresses, each final
        by rule E (finality.py) on every configured node."""
        points = unique_points(deposits)  # E5, before any node is asked
        live = self.live()
        entry = self.journal.record(self.account, live["g"])
        if entry and entry["signed"] is not None:
            raise KeyReuseError(f"generation {live['g']} already signed {entry['txid']}: use rebroadcast()")
        _check_deposits(deposits, live["g"])
        claimed = points & self._pending_inputs(live["g"])
        if claimed:
            raise NotFinalError(f"E5: {sorted(claimed)} are inputs of another pending transaction")
        require_final(self.nodes(), [{"txid": d["txid"], "index": d["index"], "value": d["value"],
                                      "script_hex": self.script(d["g"])} for d in deposits])
        deposits = [dict(d, lineage=bytes.fromhex(self.C)) for d in deposits]
        tx = builder.priced(lambda fee: builder.spend_tx(self.keys, self.account, live, deposits, fee, payment),
                            self.chain.preflight)
        return self._sign_and_submit(live["g"], tx)

    def rebroadcast(self):
        """Resubmits every signed pending transaction. Never signs."""
        signed = sorted((g, e) for (a, g), e in self.journal.pending.items()
                        if a == self.account and e["signed"] is not None)
        return [self.chain.submit(e["signed"]) for _, e in signed]

    def settle(self) -> bool:
        """Rolls off every generation before the live one once the live
        output is final by rule E on every configured node; False (nothing
        changes) while it is not, or while any node cannot show it."""
        live = self.live()
        try:
            require_final(self.nodes(), [{"txid": live["txid"], "index": live["index"], "value": live["value"],
                                          "script_hex": self.script(live["g"]), "covenant_id": self.C}])
        except NotFinalError:
            return False
        self.journal.settle_through(self.account, live["g"] - 1, live["txid"],
                                    "final: successor below the pruning point on every node")
        return True

    def release(self, statement: str):
        """Lifts the recovery quarantine on the live generation."""
        live = self.live()
        if statement != RELEASE_STATEMENT:
            raise VaultError(f"release needs the exact statement: {RELEASE_STATEMENT!r}")
        pending = self._spenders(live)
        if pending:
            raise VaultError(f"the mempool still holds spends of the live output: {pending}")
        self.journal.release(self.account, live["g"], statement)

    # ------------------------------------------------------------ signing
    def _sign_and_submit(self, g: int, tx):
        digest = self.keys.digest(tx)
        self.journal.authorize(self.account, g, digest, tx)  # durable before any signature exists
        key = self.keys.key(self.account, g)
        witness = key.sign(digest)
        if not key.verify(digest, *witness):
            raise VaultError("self-check of the Lamport witness failed")
        builder.m.set_spend(tx, 0, witness, self.keys.root(self.account, g + 1))
        dry = self.chain.preflight(tx)
        _check_preflight(dry)
        self.journal.attach_signed(self.account, g, tx, dry["local_txid"])
        return dict(self.chain.submit(tx), local_txid=dry["local_txid"], generation=g)


def _check_deposits(deposits, live_g: int):
    """Only addresses already bound to the lineage (2 .. live) can be swept."""
    for d in deposits:
        if not 2 <= d["g"] <= live_g:
            raise VaultError(f"generation {d['g']} is not a bound earlier address of this vault")


def _check_preflight(dry):
    mass = dry.get("mass") or {}
    fine = dry.get("local_accept") and mass.get("within_block_limits")
    if not fine or not mass["minimum_fee"] <= mass["fee_paid"] <= builder.MAX_FEE:
        raise VaultError(f"the signed transaction fails the pre-broadcast check: {dry}")


def _archive_if_corrupt(path: Path):
    """An intact journal is never replaced; a damaged one is kept aside."""
    if not path.exists():
        return
    try:
        PendingJournal.open(path)
    except JournalCorruptError:
        path.rename(path.with_name(f"{path.name}.corrupt-{int(time.time())}"))
        return
    raise VaultError(f"{path} is intact: nothing to recover")
