"""Design D end-to-end testnet-10 run (experimental, TESTNET ONLY).

    python -I -B run_testnet.py            # resumable: completed steps are skipped (state/chain.json)

Every node verdict is appended to results/testnet-log.jsonl. Adversarial
transactions are built from a genuinely signed transaction and mutated AFTER
signing (an attacker's position), or are signed by a sacrificial lineage whose
one-time key is spent on exactly that one invalid digest (an owner's
position). No key ever signs two digests: the signing log enforces it.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from tn_wallet import KAS, MAX_FEE, NONE, STATE, KeyReuseError, Wallet, dnet, log_event, m, sha256_file

MAIN = 1
SECOND = 2
A0_VALUE = 30 * KAS
FUNDING_DEPOSIT = 5 * KAS
LATE_DEPOSIT = 1 * KAS
PAYMENT = 3 * KAS
SACRIFICE_A0 = 2 * KAS
WRONG_ID = "ab" * 32


def copy(tx):
    return json.loads(json.dumps(tx))


class Run:
    def __init__(self, prefix=""):
        self.w = Wallet(prefix)
        self.funder = dnet("funder", STATE / "funder.key")["script_hex"]

    # ------------------------------------------------------------- helpers
    def adversarial(self, name, tx, expect, local_rule):
        """Submits an invalid transaction and records the node's verdict."""
        if self.w.step("adv/" + name):
            return
        r = self.w.submit("ADV:" + name, tx, expect_accept=False, note=local_rule)
        accepted = r.get("node", {}).get("accepted")
        self.w.done("adv/" + name, {"node": r.get("node"), "local_inputs": r.get("local_inputs"), "expected": expect,
                                     "rule": local_rule, "as_expected": accepted is False})
        if accepted:
            raise RuntimeError(f"adversarial {name} was ACCEPTED by the node: {r}")

    def precheck(self, name, tx):
        """The signed tx must pass locally, pay at least the minimum fee and at most MAX_FEE."""
        dry = self.w.submit(name, tx, True, dry_run=True)
        mass = dry["mass"]
        if not dry["local_accept"] or mass["fee_paid"] < mass["minimum_fee"] or mass["fee_paid"] > MAX_FEE:
            raise RuntimeError(f"{name} fails the pre-broadcast check: {dry}")

    def broadcast(self, name, tx):
        self.precheck(name, tx)
        r = self.w.submit(name, tx, True)
        if not r.get("node", {}).get("accepted"):
            raise RuntimeError(f"{name} rejected by the node: {r}")
        return r

    def confirm(self, name, txid, index, script, covenant):
        u = self.w.wait_output(txid, index, script)
        if (u["covenant_id"] or None) != covenant:
            raise RuntimeError(f"{name}: output carries covenant {u['covenant_id']}, expected {covenant}")
        log_event("confirmed", {"name": name, **u})
        return u

    def live_input(self, acct, live):
        return m.d_input((live["txid"], live["index"]), live["value"], self.w.root(acct, live["g"]), live["lineage"], "spend",
                         covenant=live["C"])

    # ------------------------------------------------------------- bootstrap
    def genesis_tx(self, acct, a0, fee, covenant=True):
        inp = m.d_input((a0["txid"], 0), a0["value"], self.w.root(acct, 0), NONE, "spend")
        out = m.output(a0["value"] - fee, self.w.script(acct, 1, NONE))
        if covenant:
            out = m.output(out["value"], out["script_hex"], m.covenant_id(a0["txid"], 0, [(0, out)]), 0)
        return m.transaction([inp], [out])

    def bootstrap(self, acct, value, label):
        key = f"{label}/bootstrap"
        if self.w.step(key):
            return self.w.step(key)
        a0_script = self.w.script(acct, 0, NONE)
        a0 = self.w.step(f"{label}/a0") or {"txid": self.w.fund([(a0_script, value)], f"{label} A0"), "value": value,
                                             "address": dnet("address", a0_script)["address"]}
        self.w.done(f"{label}/a0", a0)
        fee = self.w.fee_for(f"{label}/S-A", self.genesis_tx(acct, a0, 0))
        sa = self.genesis_tx(acct, a0, fee)
        C = sa["outputs"][0]["covenant_id"]
        self.w.sign(acct, 0, sa, self.w.root(acct, 1))
        self.precheck(f"{label}/S-A genesis", sa)
        if acct == MAIN:
            self.bootstrap_adversarial(acct, a0, sa, fee)
        ra = self.broadcast(f"{label}/S-A genesis", sa)
        txa = ra["node"]["txid"]
        bind_in = m.d_input((txa, 0), sa["outputs"][0]["value"], self.w.root(acct, 1), NONE, "spend", covenant=C)
        shape = m.transaction([bind_in], [m.output(sa["outputs"][0]["value"], self.w.script(acct, 2, C), C, 0)])
        fee_b = self.w.fee_for(f"{label}/S-B", shape)
        sb = m.transaction([bind_in], [m.output(sa["outputs"][0]["value"] - fee_b, self.w.script(acct, 2, C), C, 0)])
        self.w.sign(acct, 1, sb, self.w.root(acct, 2))
        self.precheck(f"{label}/S-B bind", sb)
        if acct in (MAIN, SECOND):
            self.bind_adversarial(acct, sb, "" if acct == MAIN else " [lineage 2, sufficient budget]")
        rb = self.broadcast(f"{label}/S-B bind (chained on unconfirmed S-A)", sb)
        txb = rb["node"]["txid"]
        u = self.confirm(f"{label}/S-B", txb, 0, self.w.script(acct, 2, C), C)
        live = {"g": 2, "txid": txb, "index": 0, "value": u["value"], "lineage": C, "C": C,
                "safe_address": dnet("address", self.w.script(acct, 2, C))["address"],
                "S-A": {"txid": txa, "fee": fee, "mass": ra["mass"]}, "S-B": {"txid": txb, "fee": fee_b, "mass": rb["mass"]}}
        self.w.done(key, live)
        return live

    def bootstrap_adversarial(self, acct, a0, sa, fee):
        """Invalid bootstraps, using the genuine S-A witness on altered transactions."""
        plain = self.genesis_tx(acct, a0, fee, covenant=False)
        plain["inputs"][0] = copy(sa["inputs"][0])
        self.adversarial("bootstrap without genesis covenant (A31a)", plain, "script", "S-A requires output 0 genesis")
        wrong = copy(sa)
        wrong["outputs"][0]["covenant_id"] = WRONG_ID
        self.adversarial("genesis claiming a wrong covenant id (A31b)", wrong, "consensus", "WrongGenesisCovenantId")
        v0 = copy(sa)
        v0["version"] = 0
        self.adversarial("covenant binding in a version-0 transaction", v0, "consensus in isolation", "CovenantBindingInV0")

    def bind_adversarial(self, acct, sb, suffix):
        for label, lineage in (("foreign", WRONG_ID), ("zero", NONE)):
            bad = copy(sb)
            bad["outputs"][0]["script_hex"] = self.w.script(acct, 2, lineage)
            self.adversarial(f"S-B binding a {label} lineage (A30){suffix}", bad, "script", "X6 successor state")

    # ------------------------------------------------------------- live spends
    def deposits(self, label, gens, value=LATE_DEPOSIT, acct=MAIN, lineage=None):
        key = f"deposits/{label}"
        if self.w.step(key):
            return self.w.step(key)
        C = lineage if lineage is not None else self.w.step("main/bootstrap")["C"]
        outs = [(self.w.script(acct, g, C), value) for g in gens]
        txid = self.w.fund(outs, f"deposits {label}")
        made = [{"txid": txid, "index": i, "g": g, "value": value, "lineage": C} for i, g in enumerate(gens)]
        self.w.done(key, made)
        return made

    def spend_tx(self, acct, live, deps, fee, payment=0):
        inputs = [self.live_input(acct, live)]
        inputs += [m.d_input((d["txid"], d["index"]), d["value"], self.w.root(acct, d["g"]), d["lineage"], "sweep") for d in deps]
        total = sum(i["utxo_value"] for i in inputs)
        outputs = [m.output(total - fee - payment, self.w.script(acct, live["g"] + 1, live["lineage"]), live["C"], 0)]
        if payment:
            outputs.append(m.output(payment, self.funder))
        return m.transaction(inputs, outputs)

    def advance(self, name, deps=(), payment=0, attacks=None, acct=MAIN):
        """The live generation signs one spend (sweeping `deps`). Attacks built
        from the signed transaction go out only after it passed the
        pre-broadcast check, so a published witness always has a valid spend."""
        if self.w.step(name):
            return self.w.step(name)
        live = self.w.step(live_key(acct))
        fee = self.w.fee_for(name, self.spend_tx(acct, live, deps, 0, payment))
        tx = self.spend_tx(acct, live, deps, fee, payment)
        self.w.sign(acct, live["g"], tx, self.w.root(acct, live["g"] + 1))
        self.precheck(name, tx)
        for attack in attacks or []:
            attack(tx, live)
        r = self.broadcast(name, tx)
        txid = r["node"]["txid"]
        nxt = live["g"] + 1
        u = self.confirm(name, txid, 0, self.w.script(acct, nxt, live["lineage"]), live["C"])
        if payment:
            self.confirm(name + " payment", txid, 1, self.funder, None)
        record = {"txid": txid, "account": acct, "generation": live["g"], "fee": fee, "inputs": len(tx["inputs"]),
                  "mass": r["mass"], "swept": [f"{d['txid']}:{d['index']} (A{d['g']})" for d in deps], "payment": payment,
                  "successor": {"txid": txid, "index": 0, "value": u["value"], "covenant_id": u["covenant_id"],
                                "address": dnet("address", self.w.script(acct, nxt, live["lineage"]))["address"]}}
        self.w.done(name, record)
        self.w.done(live_key(acct), dict(live, g=nxt, txid=txid, index=0, value=u["value"]))
        self.w.done(signed_key(acct, live["g"]), tx)
        return record


def live_key(acct):
    return "live" if acct == MAIN else f"live/{acct}"


def signed_key(acct, g):
    return f"signed/{g}" if acct == MAIN else f"signed/{acct}/{g}"

def main():
    run = Run()
    w = run.w
    log_event("start", {"artifact_sha256": sha256_file(m.ARTIFACT), "info": dnet("info")})
    boot = run.bootstrap(MAIN, A0_VALUE, "main")
    if not w.step("live"):
        w.done("live", {k: boot[k] for k in ("g", "txid", "index", "value", "lineage", "C")})
    import scenarios
    scenarios.main_sequence(run)
    scenarios.sacrificial(run)
    log_event("finish", {"live": w.step("live")})


if __name__ == "__main__":
    try:
        main()
    except KeyReuseError as e:
        log_event("key-reuse-refused", {"error": str(e)})
        raise
