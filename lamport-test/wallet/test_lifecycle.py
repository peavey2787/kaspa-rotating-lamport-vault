#!/usr/bin/env python3
"""End-to-end lifecycle tests of the v5 vault wallet.

Every vault transaction is validated by the official Kaspa engine and mass
calculator (vault-exec) before the simulated network accepts it. Executed
transactions are also written to results/lifecycle.test.json so run-all
replays them in the official SilverScript debugger, which compiles the .sil
itself.

Run: python -I -B wallet/test_lifecycle.py   (after run_study.py suite and
the measure crate build; see ../../run-all-*.)
"""
import hashlib
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # run with -I: import only the wallet's own modules
import engine  # noqa: E402
import vault_contract  # noqa: E402
from network import Network, Rejected  # noqa: E402
from signing_log import KeyReuseError, SigningLog  # noqa: E402
from v5_keys import GenerationKey  # noqa: E402
from vault_wallet import VaultWallet, WalletError  # noqa: E402

KEY_FORMAT = HERE.parent / "fee-study" / "V5-KEY-FORMAT.md"
RESULTS = HERE / "results"
LIFECYCLE_TESTS = RESULTS / "lifecycle.test.json"
KAT_SEED = hashlib.sha256(b"KaspaLamportVault/v5-wallet/kat-seed").digest()
# Disposable public seed for the lifecycle: never protects funds.
LIFECYCLE_SEED = hashlib.sha256(b"KaspaLamportVault/v5-wallet/lifecycle-test-seed").digest()
PAYMENT_SCRIPT = "aa20" + "44" * 32 + "87"
FUNDING = 1_000_000_000  # 10 KAS
SPENDS = 8

CONTRACT = vault_contract.VaultContract()


def documented_wallet_kat():
    """The `v5ref wallet-kat` block of V5-KEY-FORMAT.md section 8.2."""
    text = KEY_FORMAT.read_text()
    block = text.split("## 8.2", 1)[1].split("```", 2)[1]
    return dict(re.findall(r"^(\S+)\s+([0-9a-f]{64})$", block, re.M))


class WalletFixture(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="lamport-wallet-"))
        self.network = Network()
        self.wallet = self.new_wallet(self.dir / "signing.log")

    def tearDown(self):
        shutil.rmtree(self.dir)

    def new_wallet(self, log_path, account=0):
        return VaultWallet(LIFECYCLE_SEED, account, CONTRACT, SigningLog(log_path), self.network)

    def fund_and_confirm(self, value=FUNDING):
        self.network.fund(self.wallet.funding_script(), value)

    def spend(self, wallet=None, pay=0):
        wallet = wallet or self.wallet
        done = wallet.spend(PAYMENT_SCRIPT, pay) if pay else wallet.spend()
        self.network.confirm()
        return done


class Derivation(unittest.TestCase):
    def test_matches_specification_kat(self):
        kat = documented_wallet_kat()
        self.assertEqual(kat["master_seed"], KAT_SEED.hex())
        a0g0, a0g1, a1g0 = (GenerationKey(KAT_SEED, a, g) for a, g in ((0, 0), (0, 1), (1, 0)))
        self.assertEqual(kat["s[a0][g0][0][0]"], a0g0._secrets[0][0].hex())
        self.assertEqual(kat["s[a0][g0][0][1]"], a0g0._secrets[0][1].hex())
        self.assertEqual(kat["s[a0][g0][255][1]"], a0g0._secrets[255][1].hex())
        self.assertEqual(kat["s[a0][g1][0][0]"], a0g1._secrets[0][0].hex())
        self.assertEqual(kat["s[a1][g0][0][0]"], a1g0._secrets[0][0].hex())
        self.assertEqual(kat["root[a0][g0]"], a0g0.root.hex())
        self.assertEqual(kat["root[a0][g1]"], a0g1.root.hex())
        self.assertEqual(kat["root[a1][g0]"], a1g0.root.hex())

    def test_deterministic_and_distinct(self):
        roots = [GenerationKey(LIFECYCLE_SEED, a, g).root for a in (0, 1) for g in range(16)]
        self.assertEqual(len(set(roots)), len(roots))
        self.assertEqual(GenerationKey(LIFECYCLE_SEED, 0, 5).root, GenerationKey(LIFECYCLE_SEED, 0, 5).root)

    def test_short_seed_refused(self):
        with self.assertRaises(ValueError):
            GenerationKey(b"\x01" * 31, 0, 0)


class Lifecycle(WalletFixture):
    def test_create_rotate_and_spend_repeatedly(self):
        """Initial vault, a rotation, then repeated payments; every step
        engine-validated, fee within [minimum relay fee, MAX_FEE], balance
        conserved, successor at the next generation. Exported for the debugger."""
        self.fund_and_confirm()
        executed = []
        balance = FUNDING
        for step in range(SPENDS):
            pay = 0 if step == 0 else 10_000_000 * step
            done = self.spend(pay=pay)
            result = done["result"]
            self.assertTrue(result["ok"], result)
            self.assertGreaterEqual(result["fee_paid"], result["minimum_fee"])
            self.assertLessEqual(result["fee_paid"], vault_contract.MAX_FEE)
            balance -= pay + result["fee_paid"]
            state = self.wallet.locate()
            self.assertEqual((state.generation, state.outpoint, state.value), (step + 1, (result["txid"], 0), balance))
            executed.append(done)
        self.assert_one_digest_per_generation(executed)
        self.assert_revealed_secrets_never_repeat(executed)
        export(executed, self.replayed_signature_case(executed))

    def assert_one_digest_per_generation(self, executed):
        self.assertEqual([d["generation"] for d in executed], list(range(SPENDS)))
        self.assertEqual(len({d["digest"] for d in executed}), SPENDS)
        roots = {d["constructor_args"][0] for d in executed} | {executed[-1]["args"][2]}
        self.assertEqual(len(roots), SPENDS + 1)

    def assert_revealed_secrets_never_repeat(self, executed):
        revealed = [bytes.fromhex(d["args"][0][2:])[i:i + 32] for d in executed for i in range(0, 8192, 32)]
        self.assertEqual(len(set(revealed)), len(revealed))

    def replayed_signature_case(self, executed):
        """Generation 6's published witness replayed against generation 7's
        vault output: the contract must reject it (expected 'fail')."""
        previous, live = executed[-2], executed[-1]
        case = dict(live, name="reject_replayed_previous_generation_witness",
                    args=previous["args"][:2] + live["args"][2:], expect="fail")
        result = engine.run(CONTRACT.artifact_path, "execute", strip(case))
        self.assertFalse(result["ok"])
        return strip(case)

    def test_fee_and_mass_policy_refuse_before_signing(self):
        self.fund_and_confirm()
        with self.assertRaisesRegex(WalletError, "mass limit"):
            self.wallet.spend(PAYMENT_SCRIPT, 1_000)  # tiny output: storage mass far above 500,000
        with self.assertRaisesRegex(WalletError, "does not cover"):
            self.wallet.spend(PAYMENT_SCRIPT, FUNDING)
        self.assertIsNone(self.wallet.log.record(0, 0), "a refused spend must not commit the key")
        self.spend(pay=50_000_000)


class KeyReuse(WalletFixture):
    def test_second_digest_refused_same_digest_identical(self):
        self.fund_and_confirm()
        first = self.wallet.spend(PAYMENT_SCRIPT, 20_000_000)  # submitted, not confirmed
        with self.assertRaises(KeyReuseError):
            self.wallet.spend(PAYMENT_SCRIPT, 30_000_000)
        key = self.wallet.key(0)
        log_tx = self.wallet.log.record(0, 0)["tx"]
        other = dict(log_tx, outputs=[dict(log_tx["outputs"][0], value=log_tx["outputs"][0]["value"] - 1)])
        with self.assertRaises(KeyReuseError):
            self.wallet.log.authorize(0, 0, CONTRACT.digest(other, key.root), other)
        again = key.sign(bytes.fromhex(first["digest"]))
        self.assertEqual(("0x" + again[0].hex(), "0x" + again[1].hex()), tuple(first["args"][:2]))

    def test_log_survives_restart_and_crash_before_broadcast(self):
        self.fund_and_confirm()
        tx = self.wallet._build(self.wallet.locate(), PAYMENT_SCRIPT, 25_000_000)
        self.wallet.log.authorize(0, 0, CONTRACT.digest(tx, self.wallet.key(0).root), tx)  # crash right after the log write
        restarted = self.new_wallet(self.dir / "signing.log")
        with self.assertRaises(KeyReuseError):
            restarted.spend(PAYMENT_SCRIPT, 40_000_000)
        done = restarted.rebroadcast()
        self.assertEqual(done["tx"], tx)
        self.network.confirm()
        self.assertEqual(restarted.locate().generation, 1)

    def test_double_spend_of_spent_generation_rejected_by_network(self):
        self.fund_and_confirm()
        done = self.spend(pay=20_000_000)
        with self.assertRaisesRegex(Rejected, "not an unspent output"):
            self.network.submit(done, done["result"])


class Recovery(WalletFixture):
    def test_seed_only_recovery_retires_spent_generations(self):
        self.fund_and_confirm()
        for pay in (0, 15_000_000, 25_000_000):
            self.spend(pay=pay)
        restored = self.new_wallet(self.dir / "restored.log")
        state = restored.recover()
        self.assertEqual(state.generation, 3)
        for generation in range(3):
            with self.assertRaises(KeyReuseError):
                restored.log.authorize(0, generation, b"\x00" * 32, None)
        self.spend(restored, pay=5_000_000)
        self.assertEqual(restored.locate().generation, 4)

    def test_recovery_adopts_pending_spend(self):
        self.fund_and_confirm()
        self.spend(pay=10_000_000)
        pending = self.wallet.spend(PAYMENT_SCRIPT, 30_000_000)  # in the mempool when the device is lost
        restored = self.new_wallet(self.dir / "restored.log")
        restored.recover()
        with self.assertRaises(KeyReuseError):
            restored.spend(PAYMENT_SCRIPT, 99_000_000)
        self.network.evict_mempool()
        self.assertEqual(restored.rebroadcast()["tx"], pending["tx"])
        self.network.confirm()
        self.assertEqual(restored.locate().generation, 2)

    def test_deposits_to_used_or_occupied_generations_are_never_signed(self):
        self.fund_and_confirm()
        self.spend(pay=10_000_000)
        self.network.fund(self.wallet.vault_script(0), 70_000_000)  # someone pays an old vault address
        self.assertEqual([(g, v) for g, _, v in self.wallet.stranded()], [(0, 70_000_000)])
        self.network.fund(self.wallet.vault_script(1), 80_000_000)  # second deposit to the live generation
        with self.assertRaisesRegex(WalletError, "one-time key can spend only one"):
            self.wallet.spend()
        with self.assertRaisesRegex(WalletError, "already funded"):
            self.wallet.funding_script()


class ArtifactPin(unittest.TestCase):
    def test_modified_artifact_refused(self):
        workdir = Path(tempfile.mkdtemp(prefix="lamport-pin-"))
        try:
            manifest = json.loads(vault_contract.artifact_pin.MANIFEST.read_text())
            manifest["variants"][vault_contract.VARIANT]["artifact_sha256"] = "00" * 32
            (workdir / "manifest.json").write_text(json.dumps(manifest))
            with self.assertRaises(vault_contract.ArtifactMismatch):
                vault_contract.VaultContract(manifest=workdir / "manifest.json")
        finally:
            shutil.rmtree(workdir)


def strip(case):
    return {k: case[k] for k in ("name", "function", "constructor_args", "args", "tx", "expect")}


def export(executed, replay_case):
    tests = [dict(strip(d), name=f"lifecycle_generation_{d['generation']}") for d in executed] + [replay_case]
    RESULTS.mkdir(exist_ok=True)
    LIFECYCLE_TESTS.write_text(json.dumps({"tests": tests}, indent=1) + "\n")


if __name__ == "__main__":
    unittest.main(verbosity=2)
