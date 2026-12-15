"""Offline regression tests for the Design D testnet wallet layer (no network).

    python -I -B test_tn_wallet.py
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import tn_wallet as tw  # noqa: E402

SWEEP_7_MINIMUM = 49_338_400  # measured minimum relay fee of a 7-deposit sweep
SWEEP_8_MINIMUM = 55_090_600  # measured minimum relay fee of an 8-deposit sweep


class FeePolicy(unittest.TestCase):
    def test_margin_is_capped_at_max_fee(self):
        """Run 1 defect: minimum + 10 % exceeded MAX_FEE for the 7-deposit sweep."""
        fee = tw.capped_fee(SWEEP_7_MINIMUM)
        self.assertEqual(fee, tw.MAX_FEE)
        self.assertGreaterEqual(fee, SWEEP_7_MINIMUM)

    def test_shape_over_the_cap_is_refused_before_signing(self):
        with self.assertRaises(tw.FeeCapError):
            tw.capped_fee(SWEEP_8_MINIMUM)

    def test_ordinary_fee_keeps_margin(self):
        self.assertEqual(tw.capped_fee(9_073_000), 9_981_000)


class Journal(unittest.TestCase):
    def setUp(self):
        self.state = Path(tempfile.mkdtemp())
        tw.STATE = self.state
        self.w = tw.Wallet()  # new seed: new journal

    def tx(self, value):
        inp = tw.m.d_input(("11" * 32, 0), 10 * tw.KAS, self.w.root(7, 0), tw.NONE, "spend")
        return tw.m.transaction([inp], [tw.m.output(value, self.w.script(7, 1, tw.NONE))])

    def test_second_digest_refused_same_digest_identical(self):
        first = self.tx(9 * tw.KAS)
        self.w.sign(7, 0, first, self.w.root(7, 1))
        again = self.tx(9 * tw.KAS)
        self.w.sign(7, 0, again, self.w.root(7, 1))
        self.assertEqual(first["inputs"][0]["d_args"], again["inputs"][0]["d_args"])
        with self.assertRaises(tw.KeyReuseError):
            self.w.sign(7, 0, self.tx(9 * tw.KAS - 1), self.w.root(7, 1))

    def test_existing_seed_without_journal_refused(self):
        (self.state / "journal.jsonl").unlink()
        with self.assertRaises(tw.JournalMissingError):
            tw.Wallet()

    def test_refusal_survives_restart(self):
        self.w.sign(7, 0, self.tx(9 * tw.KAS), self.w.root(7, 1))
        restarted = tw.Wallet()
        with self.assertRaises(tw.KeyReuseError):
            restarted.sign(7, 0, self.tx(8 * tw.KAS), restarted.root(7, 1))


class DisposableRaceKey(unittest.TestCase):
    """The only journal bypass refuses everything but the disposable race lineage."""

    def setUp(self):
        self.state = Path(tempfile.mkdtemp())
        tw.STATE = self.state
        import race_test
        self.race = race_test

    def tx(self, w, account, value):
        inp = tw.m.d_input(("22" * 32, 0), 10 * tw.KAS, w.root(account, 2), tw.NONE, "spend")
        return tw.m.transaction([inp], [tw.m.output(value, w.script(account, 3, tw.NONE))])

    def test_normal_wallet_refused(self):
        w = tw.Wallet()
        with self.assertRaises(self.race.NotDisposableError):
            self.race.compromise_sign(w, self.race.ACCT, 2, self.tx(w, self.race.ACCT, tw.KAS), w.root(self.race.ACCT, 3),
                                      self.state / "c.jsonl")
        self.assertFalse((self.state / "c.jsonl").exists())

    def test_other_account_refused(self):
        w = tw.Wallet(self.race.DISPOSABLE)
        with self.assertRaises(self.race.NotDisposableError):
            self.race.compromise_sign(w, 2, 2, self.tx(w, 2, tw.KAS), w.root(2, 3), self.state / "c.jsonl")

    def test_disposable_wallet_is_independent_and_recorded(self):
        normal, disposable = tw.Wallet(), tw.Wallet(self.race.DISPOSABLE)
        self.assertNotEqual(normal.seed, disposable.seed)
        a = self.tx(disposable, self.race.ACCT, tw.KAS)
        disposable.sign(self.race.ACCT, 2, a, disposable.root(self.race.ACCT, 3))
        b = self.tx(disposable, self.race.ACCT, tw.KAS - 1)
        self.race.compromise_sign(disposable, self.race.ACCT, 2, b, disposable.root(self.race.ACCT, 3), self.state / "c.jsonl")
        record = json.loads((self.state / "c.jsonl").read_text())
        self.assertEqual(record["status"], "PERMANENTLY COMPROMISED")
        self.assertNotEqual(record["first_digest"], record["second_digest"])
        self.assertIsNone(normal.journal.record(self.race.ACCT, 2))
        with self.assertRaises(tw.KeyReuseError):  # the normal signing path still refuses
            disposable.sign(self.race.ACCT, 2, b, disposable.root(self.race.ACCT, 3))


if __name__ == "__main__":
    unittest.main(verbosity=2)
