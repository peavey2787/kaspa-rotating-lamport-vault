"""Regression tests for the Design D wallet: rolling journal, deterministic
transactions, recovery from the UTXO set (offline; no network).

    python -I -B test_dwallet.py

The chain is an in-memory UTXO set, but every transaction is priced and
checked by the official engine and mass calculator (`dnet submit --dry-run`,
offline), so each accepted spend is one the node's script rules accept.
"""
import json
import os
import random
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

DESIGN_D = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(DESIGN_D))

from dwallet import builder  # noqa: E402
from dwallet.chain import DnetChain  # noqa: E402
from dwallet.finality import NotFinalError  # noqa: E402
from dwallet.journal import (JournalCorruptError, JournalError, JournalMissingError, KeyReuseError,  # noqa: E402
                             PendingJournal, QuarantinedError)
from dwallet.keys import VaultKeys  # noqa: E402
from dwallet.vault import RELEASE_STATEMENT, DesignDVault, VaultError  # noqa: E402

m = builder.m
KAS = m.KAS
ACCOUNT = 3
PAYEE = "51"  # anyone-can-spend payee script: a payment output only, never an input here


class FakeChain:
    """UTXO set + mempool + pruning point. preflight is the official offline dry run.
    `answer` overrides fields of the evidence reply (None drops one; "down"
    makes the node unreachable); `calls` records every node query in order."""
    network = "testnet-10"

    def __init__(self):
        self.utxos, self.mempool, self.daa, self.submitted, self.hold = {}, {}, 1_000, [], False
        self.pruning_daa, self.answer, self.calls = 0, {}, []
        self.real = DnetChain()

    def finalize(self):
        """Everything accepted so far falls below the pruning point."""
        self.pruning_daa, self.daa = self.daa + 1, self.daa + 2

    def evidence(self, scripts):
        self.calls.append("evidence")
        if self.answer.get("down"):
            raise ConnectionError("node unavailable")
        wanted = set(scripts)
        reply = {"network_id": self.network, "is_synced": True, "has_utxo_index": True,
                 "pruning_point_daa_score": self.pruning_daa,
                 "utxos": [dict(u) for u in self.utxos.values() if u["script_hex"] in wanted]}
        reply.update({k: v for k, v in self.answer.items() if k != "down"})
        return {k: v for k, v in reply.items() if v is not None}

    def witness(self):
        """An independent node that currently sees the same UTXO set."""
        other = FakeChain()
        other.utxos = {k: dict(v) for k, v in self.utxos.items()}
        other.pruning_daa = self.pruning_daa
        return other

    def fund(self, script_hex, value, covenant=None):
        txid = os.urandom(32).hex()
        self.utxos[(txid, 0)] = {"txid": txid, "index": 0, "value": value, "script_hex": script_hex,
                                 "covenant_id": covenant, "block_daa_score": self.daa}
        return {"txid": txid, "index": 0, "value": value}

    def unspent(self, scripts):
        self.calls.append("unspent")
        wanted = set(scripts)
        return [dict(u) for u in self.utxos.values() if u["script_hex"] in wanted]

    def spenders(self, script):
        return [{"txid": txid, "spends": [f"{i['prev_txid']}:{i['prev_index']}" for i in tx["inputs"]]}
                for txid, tx in self.mempool.items()
                if any(self.script_of(i) == script for i in tx["inputs"])]

    def script_of(self, raw):
        u = self.utxos.get((raw["prev_txid"], raw["prev_index"]))
        return u and u["script_hex"]

    def preflight(self, tx):
        return self.real.preflight(tx)

    def submit(self, tx):
        self.submitted.append(tx)
        dry = self.preflight(tx)
        points = [(i["prev_txid"], i["prev_index"]) for i in tx["inputs"]]
        if not dry["local_accept"] or any(p not in self.utxos for p in points):
            return {"node": {"accepted": False}}
        if self.hold:
            self.mempool[dry["local_txid"]] = tx
        else:
            self.apply(dry["local_txid"], tx)
        return {"node": {"accepted": True, "txid": dry["local_txid"]}}

    def apply(self, txid, tx):
        self.mempool.pop(txid, None)
        undo = {p: self.utxos.pop(p) for p in [(i["prev_txid"], i["prev_index"]) for i in tx["inputs"]]}
        for n, out in enumerate(tx["outputs"]):
            self.utxos[(txid, n)] = {"txid": txid, "index": n, "value": out["value"], "script_hex": out["script_hex"],
                                     "covenant_id": out.get("covenant_id"), "block_daa_score": self.daa}
        return undo

    def reorg(self, txid, tx, undo):
        """Undo an accepted transaction (a reorganization below finality)."""
        for n in range(len(tx["outputs"])):
            self.utxos.pop((txid, n))
        self.utxos.update(undo)


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.path = self.dir / "journal.jsonl"
        self.keys = VaultKeys(os.urandom(32))
        self.chain = FakeChain()
        a0 = self.chain.fund(self.keys.script(ACCOUNT, 0, m.NONE), 20 * KAS)
        self.vault, answers = DesignDVault.bootstrap(self.keys, ACCOUNT, a0, self.path, self.chain)
        self.assertTrue(all(a["node"]["accepted"] for a in answers))

    def reopen(self):
        return DesignDVault.open(self.keys, ACCOUNT, self.vault.C, self.path, self.chain)

    def unspend(self, sent, live):
        """Takes an accepted spend of `live` back out of the chain (a reorganization)."""
        tx = self.vault.journal.record(ACCOUNT, live["g"])["signed"]
        self.chain.reorg(sent["local_txid"], tx, {(live["txid"], live["index"]): {
            "txid": live["txid"], "index": live["index"], "value": live["value"],
            "script_hex": self.vault.script(live["g"]), "covenant_id": self.vault.C, "block_daa_score": self.chain.daa}})
        return tx

    def deposit(self, g, value=KAS, final=True):
        """A deposit at generation g's address; final (below the pruning point) unless asked otherwise."""
        d = dict(self.chain.fund(self.vault.script(g), value), g=g)
        if final:
            self.chain.finalize()
        return d


class Journal(unittest.TestCase):
    def setUp(self):
        self.path = Path(tempfile.mkdtemp()) / "journal.jsonl"
        self.j = PendingJournal.create(self.path)

    def test_one_digest_per_key_survives_restart(self):
        self.j.authorize(1, 4, b"\x01" * 32, {"t": 1})
        self.j.authorize(1, 4, b"\x01" * 32, {"t": 1})
        with self.assertRaises(KeyReuseError):
            PendingJournal.open(self.path).authorize(1, 4, b"\x02" * 32, {"t": 2})

    def test_missing_journal_is_never_treated_as_empty(self):
        self.path.unlink()
        with self.assertRaises(JournalMissingError):
            PendingJournal.open(self.path)

    def test_create_refuses_to_replace(self):
        with self.assertRaises(JournalError):
            PendingJournal.create(self.path)

    def test_bit_flip_detected(self):
        self.j.authorize(1, 4, b"\x01" * 32, {"t": 1})
        raw = self.path.read_text().replace('"generation": 4', '"generation": 5')
        self.path.write_text(raw)
        with self.assertRaises(JournalCorruptError):
            PendingJournal.open(self.path)

    def test_torn_last_line_detected(self):
        self.j.authorize(1, 4, b"\x01" * 32, {"t": 1})
        self.path.write_bytes(self.path.read_bytes()[:-9])
        with self.assertRaises(JournalCorruptError):
            PendingJournal.open(self.path)

    def test_wrong_header_and_orphan_signed_detected(self):
        self.path.write_text("")
        with self.assertRaises(JournalCorruptError):
            PendingJournal.open(self.path)
        j = PendingJournal.create(self.dir_file("b"))
        j._append({"kind": "pending", "account": 1, "generation": 2, "digest": "00", "tx": {}})
        lines = j.path.read_text().splitlines()
        j.path.write_text(lines[0] + "\n" + lines[1].replace("pending", "signed") + "\n")
        with self.assertRaises(JournalCorruptError):
            PendingJournal.open(j.path)

    def dir_file(self, name):
        return self.path.with_name(name)

    def test_settle_rolls_entries_off_and_refuses_forever(self):
        for g in (2, 3, 4):
            self.j.authorize(1, g, bytes([g]) * 32, {"g": g})
        self.j.settle_through(1, 3, "aa" * 32, "test")
        reopened = PendingJournal.open(self.path)
        self.assertEqual(sorted(reopened.pending), [(1, 4)])
        self.assertFalse(self.path.with_name(self.path.name + ".tmp").exists())
        for g in (0, 1, 3):  # even the digest it once signed: settled keys never sign again
            with self.assertRaises(KeyReuseError):
                reopened.authorize(1, g, bytes([g]) * 32, {"g": g})
        reopened.authorize(2, 0, b"\x07" * 32, {})  # other accounts are untouched

    def test_quarantine_until_release(self):
        j = PendingJournal.create(self.dir_file("q"), quarantined={(1, 5): {"reason": "r", "spenders": []}})
        with self.assertRaises(QuarantinedError):
            j.authorize(1, 5, b"\x01" * 32, {})
        j.release(1, 5, "statement")
        PendingJournal.open(j.path).authorize(1, 5, b"\x01" * 32, {})


class Determinism(Base):
    SNIPPET = r"""
import json, sys
sys.path.insert(0, sys.argv[1])
from dwallet import builder
from dwallet.chain import DnetChain
from dwallet.keys import VaultKeys
a = json.loads(sys.argv[2])
keys = VaultKeys(bytes.fromhex(a["seed"]))
tx = builder.priced(lambda fee: builder.spend_tx(keys, a["account"], a["live"], a["deposits"], fee,
                                                 tuple(a["payment"])), DnetChain().preflight)
print(keys.digest(tx).hex())
"""

    def intent(self):
        live = dict(self.vault.live())
        live["lineage"] = live["lineage"].hex()
        deposits = [dict(self.deposit(g), lineage=self.vault.C) for g in (2, 2)]
        return {"seed": self.keys.seed.hex(), "account": ACCOUNT, "live": live, "deposits": deposits,
                "payment": [PAYEE, KAS]}

    def test_same_digest_across_processes_and_deposit_order(self):
        self.vault.spend()  # live generation 3 with deposits at 2
        args = self.intent()
        digests = {subprocess.run([sys.executable, "-I", "-B", "-c", self.SNIPPET, str(DESIGN_D), json.dumps(args)],
                                  capture_output=True, text=True, check=True).stdout.strip() for _ in range(2)}
        random.shuffle(args["deposits"])
        digests.add(subprocess.run([sys.executable, "-I", "-B", "-c", self.SNIPPET, str(DESIGN_D), json.dumps(args)],
                                   capture_output=True, text=True, check=True).stdout.strip())
        self.assertEqual(len(digests), 1, digests)

    def test_crash_after_commit_rebuilds_the_same_digest_only(self):
        live = self.vault.live()
        tx = builder.priced(lambda fee: builder.spend_tx(self.keys, ACCOUNT, live, (), fee, (PAYEE, KAS)),
                            self.chain.preflight)
        self.vault.journal.authorize(ACCOUNT, live["g"], self.keys.digest(tx), tx)  # then the process dies
        restarted = self.reopen()
        with self.assertRaises(KeyReuseError):
            restarted.spend(payment=(PAYEE, 2 * KAS))
        self.assertTrue(restarted.spend(payment=(PAYEE, KAS))["node"]["accepted"])

    def test_duplicate_deposit_refused_before_signing(self):
        d = self.deposit(2)
        self.chain.calls.clear()
        with self.assertRaises(NotFinalError):
            self.vault.spend(deposits=[d, d])
        self.assertEqual(self.chain.calls, [])  # refused before any node was asked
        self.assertIsNone(self.vault.journal.record(ACCOUNT, self.vault.live()["g"]))


class Operations(Base):
    def test_rotations_payments_sweeps_settle_and_roll_off(self):
        self.vault.spend()
        self.vault.spend(payment=(PAYEE, KAS))
        self.vault.spend(deposits=[self.deposit(2), self.deposit(3)])
        self.assertEqual(self.vault.live()["g"], 5)
        self.assertFalse(self.vault.settle())  # not final: nothing rolls off
        self.assertEqual(len(self.vault.journal.pending), 5)
        self.chain.finalize()
        self.assertTrue(self.vault.settle())
        self.assertEqual(self.reopen().journal.pending, {})
        self.assertEqual(self.vault.journal.high_water(ACCOUNT), 4)
        self.assertTrue(self.vault.spend()["node"]["accepted"])

    def test_vault_spends_use_only_vault_inputs(self):
        """No Schnorr after A0: every input of every wallet transaction is a Design D input."""
        self.vault.spend(payment=(PAYEE, KAS))
        self.vault.spend(deposits=[self.deposit(2)])
        self.assertTrue(all("constructor_args" in i for tx in self.chain.submitted for i in tx["inputs"]))

    def test_rebroadcast_never_signs(self):
        self.chain.hold = True  # broadcast, not yet in a block
        sent = self.vault.spend(payment=(PAYEE, KAS))
        self.keys.key(ACCOUNT, sent["generation"]).sign = self.fail
        with self.assertRaises(KeyReuseError):
            self.reopen().spend()
        answers = self.reopen().rebroadcast()
        self.assertEqual(answers[-1]["node"]["txid"], sent["local_txid"])  # the identical transaction

    def test_overspend_and_foreign_generation_refused_before_signing(self):
        g = self.vault.live()["g"]
        with self.assertRaises(builder.InsufficientFundsError):
            self.vault.spend(payment=(PAYEE, 30 * KAS))
        with self.assertRaises(VaultError):
            self.vault.spend(deposits=[dict(self.deposit(2), g=1)])
        self.assertIsNone(self.vault.journal.record(ACCOUNT, g))

    def test_mass_limit_refused_before_signing(self):
        deposits = [self.deposit(2, KAS) for _ in range(8)]
        with self.assertRaises((builder.FeeCapError, builder.MassLimitError)):
            self.vault.spend(deposits=deposits)
        self.assertIsNone(self.vault.journal.record(ACCOUNT, self.vault.live()["g"]))


class Reorganization(Base):
    def test_reorg_below_finality_cannot_cause_a_second_signature(self):
        self.vault.spend()
        live = self.vault.live()
        g = live["g"]
        self.unspend(self.vault.spend(payment=(PAYEE, KAS)), live)
        self.assertEqual(self.vault.live()["g"], g)  # the reorganized-away generation is live again
        self.assertFalse(self.vault.settle())
        with self.assertRaises(KeyReuseError):
            self.vault.spend(payment=(PAYEE, 2 * KAS))
        with self.assertRaises(KeyReuseError):
            self.vault.spend()
        self.assertTrue(self.vault.rebroadcast()[-1]["node"]["accepted"])  # the same signed transaction
        self.assertEqual(self.vault.live()["g"], g + 1)


class NodeView(Base):
    def test_fabricated_live_output_refused(self):
        """A node shows a C-carrying output the journal cannot explain."""
        self.vault.spend()
        live = self.vault.live()
        self.chain.utxos.pop((live["txid"], live["index"]))
        self.chain.fund(self.vault.script(live["g"] + 1), 50 * KAS, covenant=self.vault.C)
        with self.assertRaises(VaultError):
            self.vault.spend()
        self.assertIsNone(self.vault.journal.record(ACCOUNT, live["g"] + 1))

    def test_two_lineage_outputs_refused(self):
        self.chain.fund(self.vault.script(5), KAS, covenant=self.vault.C)
        self.chain.fund(self.vault.script(6), KAS, covenant=self.vault.C)
        with self.assertRaises(VaultError):
            self.vault.spend()

    def test_stale_node_cannot_reach_settled_generations(self):
        self.vault.spend()
        self.chain.finalize()
        self.vault.settle()
        stale = dict(self.chain.utxos)
        self.vault.spend()
        settled = self.vault.journal.high_water(ACCOUNT)
        self.chain.utxos = stale  # the node forgets the latest spend
        self.assertEqual(self.vault.live()["g"], settled + 1)  # only the unsettled one: same digest, rebroadcast
        with self.assertRaises(KeyReuseError):
            self.vault.spend(payment=(PAYEE, KAS))

    def test_used_unbound_keys_never_sign_again(self):
        """d_scenarios L3-L5: a late deposit at A0/A1 is spendable by key 0/1, so the wallet must refuse."""
        late = self.chain.fund(self.keys.script(ACCOUNT, 0, m.NONE), KAS)
        sa = builder.genesis_tx(self.keys, ACCOUNT, late, 1_000_000)
        with self.assertRaises(KeyReuseError):  # pending: committed to the real S-A digest
            self.vault.journal.authorize(ACCOUNT, 0, self.keys.digest(sa), sa)
        self.vault.spend()
        self.chain.finalize()
        self.assertTrue(self.vault.settle())
        self.assertGreaterEqual(self.vault.journal.high_water(ACCOUNT), 1)
        for g in (0, 1):  # settled: refused whatever the digest
            with self.assertRaises(KeyReuseError):
                self.vault.journal.authorize(ACCOUNT, g, self.keys.digest(sa), sa)


class Finality(Base):
    """R7, rule E (finality.py): no key signs over an output a node could still undo."""

    def refused(self, deposits, error=NotFinalError):
        g = self.vault.live()["g"]
        with self.assertRaises(error):
            self.vault.spend(deposits=deposits)
        self.assertIsNone(self.vault.journal.record(ACCOUNT, g))  # nothing committed, nothing signed

    def test_deposit_not_yet_final_refused_then_swept(self):
        d = self.deposit(2, final=False)
        self.refused([d])
        self.chain.finalize()
        self.assertTrue(self.vault.spend(deposits=[d])["node"]["accepted"])

    def test_pruning_point_boundary_is_strict(self):
        d = self.deposit(2)
        entry = self.chain.utxos[(d["txid"], d["index"])]
        entry["block_daa_score"] = self.chain.pruning_daa  # accepted in the pruning point's own DAA score
        self.refused([d])
        entry["block_daa_score"] = self.chain.pruning_daa + 1
        self.refused([d])
        entry["block_daa_score"] = self.chain.pruning_daa - 1
        self.assertTrue(self.vault.spend(deposits=[d])["node"]["accepted"])

    def test_sender_double_spend_before_finality(self):
        d = self.deposit(2, final=False)
        self.chain.utxos.pop((d["txid"], d["index"]))  # the sender's conflicting spend won
        self.chain.finalize()
        self.refused([d])

    def test_reorg_reaccepts_deposit_later_and_the_wait_restarts(self):
        d = self.deposit(2)
        self.chain.daa += 10
        self.chain.utxos[(d["txid"], d["index"])]["block_daa_score"] = self.chain.daa  # re-accepted higher up
        self.refused([d])

    def test_wrong_value_or_address_refused(self):
        self.vault.spend()  # live generation 3: generations 2 and 3 are both sweepable
        d = self.deposit(3)
        self.refused([dict(d, value=d["value"] + 1)])
        self.refused([dict(d, g=2)])

    def test_malformed_outpoints_refused_before_any_node_query(self):
        d = self.deposit(2)
        self.chain.calls.clear()
        for bad in (dict(d, txid=d["txid"].upper()), dict(d, txid=d["txid"][:-2]), dict(d, index=True),
                    dict(d, index=-1), dict(d, index=2 ** 32), dict(d, index="0")):
            with self.assertRaises(NotFinalError):
                self.vault.spend(deposits=[bad])
        self.assertEqual(self.chain.calls, [])

    def test_deposit_claimed_by_another_pending_transaction_refused(self):
        d = self.deposit(2)
        other = {"inputs": [{"prev_txid": d["txid"], "prev_index": d["index"]}]}
        self.vault.journal.authorize(ACCOUNT, self.vault.live()["g"] + 7, b"\x05" * 32, other)
        self.refused([d])

    def test_unusable_node_refuses(self):
        d = self.deposit(2)
        for answer in ({"down": True}, {"is_synced": False}, {"has_utxo_index": False},
                       {"network_id": "mainnet"}, {"pruning_point_daa_score": None}, {"utxos": None}):
            self.chain.answer = answer
            self.refused([d])
            self.assertFalse(self.vault.settle())
        self.chain.answer = {}
        self.assertTrue(self.vault.spend(deposits=[d])["node"]["accepted"])

    def test_deposit_seen_by_one_node_only(self):
        witness = self.chain.witness()
        d = self.deposit(2)  # the witness never saw it
        witness.pruning_daa = self.chain.pruning_daa
        self.vault.witnesses = (witness,)
        self.refused([d])

    def test_nodes_disagree_on_acceptance(self):
        d = self.deposit(2)
        witness = self.chain.witness()
        witness.utxos[(d["txid"], d["index"])]["block_daa_score"] -= 1
        self.vault.witnesses = (witness,)
        self.refused([d])

    def test_lagging_witness_is_only_more_conservative(self):
        d = self.deposit(2)
        witness = self.chain.witness()
        self.chain.finalize()  # the chain's own pruning point moves further ahead
        self.vault.witnesses = (witness,)
        witness.pruning_daa = self.chain.utxos[(d["txid"], d["index"])]["block_daa_score"]  # not past it yet
        self.refused([d])
        witness.pruning_daa += 1  # lags the chain's pruning point but is past the deposit
        self.assertLess(witness.pruning_daa, self.chain.pruning_daa)
        self.assertTrue(self.vault.spend(deposits=[d])["node"]["accepted"])

    def test_witness_unavailable_refuses(self):
        d = self.deposit(2)
        witness = self.chain.witness()
        witness.answer = {"down": True}
        self.vault.witnesses = (witness,)
        self.refused([d])

    def test_batch_is_all_or_nothing(self):
        final, fresh = self.deposit(2), self.deposit(2, final=False)
        self.refused([final, fresh])
        self.assertIn((final["txid"], final["index"]), self.chain.utxos)

    def test_settle_waits_for_the_live_output_on_every_node(self):
        self.vault.spend()
        self.assertFalse(self.vault.settle())
        self.chain.finalize()
        witness = self.chain.witness()
        witness.pruning_daa = 0
        self.vault.witnesses = (witness,)
        self.assertFalse(self.vault.settle())  # one node cannot show it final yet
        witness.pruning_daa = self.chain.pruning_daa
        self.assertTrue(self.vault.settle())
        self.assertEqual(self.vault.journal.pending, {})


class Recovery(Base):
    def lose_journal(self):
        self.vault.spend()
        self.vault.spend(payment=(PAYEE, KAS))
        self.path.unlink()

    def test_lost_journal_refuses_then_recovers_quarantined(self):
        self.lose_journal()
        with self.assertRaises(JournalMissingError):
            self.reopen()
        vault, report = DesignDVault.recover(self.keys, ACCOUNT, self.vault.C, self.path, self.chain)
        g = report["live"]["g"]
        self.assertEqual((g, report["mempool_spenders"]), (4, []))
        with self.assertRaises(QuarantinedError):
            vault.spend()
        with self.assertRaises(VaultError):
            vault.release("ok")
        vault.release(RELEASE_STATEMENT)
        self.assertTrue(vault.spend()["node"]["accepted"])
        with self.assertRaises(KeyReuseError):  # spent generations were settled by recovery
            vault.journal.authorize(ACCOUNT, g - 1, b"\x00" * 32, {})

    def test_recovery_waits_for_a_pending_spend(self):
        self.vault.spend()
        live = self.vault.live()
        tx = builder.priced(lambda fee: builder.spend_tx(self.keys, ACCOUNT, live, (), fee, (PAYEE, KAS)),
                            self.chain.preflight)
        sent = self.vault._sign_and_submit(live["g"], tx)  # signed and broadcast ...
        self.unspend(sent, live)
        self.chain.mempool[sent["local_txid"]] = tx  # ... still only in the mempool
        self.path.unlink()  # ... when the device is lost
        vault, report = DesignDVault.recover(self.keys, ACCOUNT, self.vault.C, self.path, self.chain)
        self.assertEqual(report["mempool_spenders"], [sent["local_txid"]])
        with self.assertRaises(VaultError):
            vault.release(RELEASE_STATEMENT)  # a spend is pending: no release
        self.chain.apply(sent["local_txid"], tx)  # it confirms
        self.assertEqual(vault.live()["g"], live["g"] + 1)  # continuity through the recorded spender
        self.assertTrue(vault.spend()["node"]["accepted"])

    def test_corrupt_journal_archived_intact_journal_kept(self):
        with self.assertRaises(VaultError):
            DesignDVault.recover(self.keys, ACCOUNT, self.vault.C, self.path, self.chain)
        self.path.write_text(self.path.read_text()[:-5] + "x\n")
        DesignDVault.recover(self.keys, ACCOUNT, self.vault.C, self.path, self.chain)
        self.assertEqual(len(list(self.dir.glob("journal.jsonl.corrupt-*"))), 1)

    def test_unexplained_live_after_recovery_refused(self):
        """After recovery, a spend from elsewhere that recovery did not see is refused, not adopted."""
        self.lose_journal()
        vault, _ = DesignDVault.recover(self.keys, ACCOUNT, self.vault.C, self.path, self.chain)
        live = vault.live()
        self.chain.utxos.pop((live["txid"], live["index"]))
        self.chain.fund(vault.script(live["g"] + 1), KAS, covenant=vault.C)
        with self.assertRaises(VaultError):
            vault.live()


if __name__ == "__main__":
    unittest.main(verbosity=2)
