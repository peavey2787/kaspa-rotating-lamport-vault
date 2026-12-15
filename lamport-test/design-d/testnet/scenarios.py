"""Design D testnet sequence: rotations, payment, late-deposit sweeps and the
adversarial transactions, each sent to a real testnet-10 node."""
import json

from run_testnet import SECOND, live_key, signed_key
from tn_wallet import KAS, NONE, FeeCapError, KeyReuseError, dnet, log_event, m

MAIN = 1
FUNDING_DEPOSIT = 5 * KAS
LATE_DEPOSIT = 1 * KAS
PAYMENT = 3 * KAS
SACRIFICE_A0 = 2 * KAS
ATTACKER_SCRIPT = m.baseline.ORDINARY_SCRIPT  # an address no one controls here
MAX_SWEEP = 7


def copy(tx):
    return json.loads(json.dumps(tx))


# ------------------------------------------------------------ attack builders
# Each takes the genuinely signed transaction and returns an altered copy that
# keeps the genuine witness (the attacker cannot sign).

def attack(run, name, expect, rule, mutate):
    def go(tx, live):
        run.adversarial(name, mutate(copy(tx), live), expect, rule)
    return go


def deposit_only(run, dep_index):
    """The swept deposit spent without the live vault (input 0 is the deposit)."""
    def mutate(tx, live):
        dep = tx["inputs"][dep_index]
        return m.transaction([dep], [m.output(dep["utxo_value"] - 30_000_000, ATTACKER_SCRIPT)])
    return mutate


def live_at_index_1(tx, live):
    tx["inputs"] = [tx["inputs"][1], tx["inputs"][0]]
    tx["outputs"][0]["authorizing_input"] = 1
    return tx


def redirect_successor(tx, live):
    tx["outputs"][0]["script_hex"] = ATTACKER_SCRIPT
    return tx


def payment_amount(tx, live):
    tx["outputs"][1]["value"] += 1
    tx["outputs"][0]["value"] -= 1
    return tx


def payment_script(tx, live):
    tx["outputs"][1]["script_hex"] = ATTACKER_SCRIPT
    return tx


def continuation_on_output_1(tx, live):
    tx["outputs"][0], tx["outputs"][1] = tx["outputs"][1], tx["outputs"][0]
    return tx


def wrong_continuation_id(tx, live):
    tx["outputs"][0]["covenant_id"] = "ab" * 32
    return tx


def bad_authorizing_index(tx, live):
    tx["outputs"][0]["authorizing_input"] = 5
    return tx


def oversized(run, extra):
    def mutate(tx, live):
        for d in extra:
            tx["inputs"].append(m.d_input((d["txid"], d["index"]), d["value"], run.w.root(MAIN, d["g"]), d["lineage"], "sweep"))
            tx["outputs"][0]["value"] += d["value"]
        return tx
    return mutate


def replay(run, generation):
    """The previous generation's published witness on the current spend."""
    def mutate(tx, live):
        old = run.w.step(f"signed/{generation}")
        tx["inputs"][0]["d_args"] = old["inputs"][0]["d_args"]
        return tx
    return mutate


# ------------------------------------------------------------ main lineage

def main_sequence(run):
    w = run.w
    w.done("safe_address", {"address": w.step("main/bootstrap")["safe_address"],
                            "verified": "S-B output accepted carrying C with lineage C in its script"})
    fund = run.deposits("funding A2", [2], FUNDING_DEPOSIT)
    run.advance("rotation g2->g3 sweeping the A2 funding deposit", fund, attacks=[
        attack(run, "deposit spent without the live vault (sweep entry at input 0)", "script", "W1", deposit_only(run, 1)),
        attack(run, "live vault at input index 1", "script", "X1/W1", live_at_index_1),
        attack(run, "continuation with a wrong covenant id", "consensus", "WrongGenesisCovenantId", wrong_continuation_id),
        attack(run, "authorizing input out of range", "consensus", "AuthInputOutOfBounds", bad_authorizing_index),
    ])
    run.advance("rotation g3->g4", attacks=[
        attack(run, "generation 2's published witness replayed on generation 3", "script", "Lamport/nextRoot", replay(run, 2)),
        attack(run, "successor redirected to an attacker address", "script", "X6/Lamport", redirect_successor),
    ])
    run.advance("payment g4->g5", payment=PAYMENT, attacks=[
        attack(run, "payment amount altered after signing", "script", "Lamport", payment_amount),
        attack(run, "payment script altered after signing", "script", "Lamport", payment_script),
        attack(run, "continuation moved to output 1", "script", "X3", continuation_on_output_1),
    ])
    key_reuse_check(run)
    late = run.deposits("late A2", [2])
    run.advance("sweep: one late deposit at A2", late, attacks=[
        attack(run, "late deposit swept without the live vault", "script", "W1", deposit_only(run, 1)),
    ])
    conflicting_and_double_spend(run, late)
    multi = run.deposits("generations A2..A5", [2, 3, 4, 5])
    run.advance("sweep: four deposits from generations A2..A5", multi)
    halted(run)
    second_sequence(run)


def halted(run):
    """Run 1 defect (fixed): the 7-deposit sweep's fee, minimum + 10 %, was
    0.5427 KAS > MAX_FEE and was only caught after signing, when an attack
    variant had already published the witness. Generation 8 of lineage 1 is
    committed to that digest and can never sign again: lineage 1 ends at g8."""
    w = run.w
    if not w.step("main/halted"):
        w.done("main/halted", {"live": w.step("live"), "journal_digest": w.journal.record(MAIN, 8)["digest"],
                               "stranded_deposits": w.step("deposits/max sweep") + w.step("conflict/leftover")})


def second_sequence(run):
    """Lineage 2 (account 2): the steps run 1 could not finish, with the fixes."""
    w = run.w
    acct = SECOND
    boot = run.bootstrap(acct, 20 * KAS, "second")
    if not w.step(live_key(acct)):
        w.done(live_key(acct), {k: boot[k] for k in ("g", "txid", "index", "value", "lineage", "C")})
    tag = " [lineage 2, sufficient budget]"
    run.advance("lineage 2: payment g2->g3", payment=PAYMENT, acct=acct, attacks=[
        attack(run, "payment amount altered after signing" + tag, "script", "Lamport", payment_amount),
        attack(run, "payment script altered after signing" + tag, "script", "Lamport", payment_script),
        attack(run, "successor redirected to an attacker address" + tag, "script", "X6", redirect_successor),
    ])
    many = run.deposits("lineage 2 max sweep", [2, 2, 2, 2, 2, 2, 2, 2], acct=acct, lineage=boot["C"])
    try:
        w.fee_for("eight-deposit shape", run.spend_tx(acct, w.step(live_key(acct)), many, 0))
        refused = "NOT REFUSED"
    except FeeCapError as e:
        refused = f"refused before signing: {e}"
    w.done("lineage 2: 8-deposit shape", {"wallet": refused})
    run.advance(f"lineage 2: sweep of {MAX_SWEEP} deposits (maximum)", many[:MAX_SWEEP], acct=acct)
    run.advance("lineage 2: sweep of the eighth deposit", many[MAX_SWEEP:], acct=acct)
    unbound_deposit(run, acct)
    tag = " [lineage 2, 2M-unit budget]"
    run.advance("lineage 2: payment g5->g6", payment=PAYMENT, acct=acct, attacks=[
        attack(run, "payment amount altered after signing" + tag, "script", "Lamport", payment_amount),
        attack(run, "payment script altered after signing" + tag, "script", "Lamport", payment_script),
        unbound_against_live(run, acct),
    ])


def unbound_against_live(run, acct):
    """The signed live spend (genuine witness) plus a deposit at unbound A1:
    every input exists, so the node runs the scripts; the deposit fails W2."""
    def go(tx, live):
        dep = run.w.step(f"deposits/unbound A1 (account {acct})")[0]
        bad = copy(tx)
        bad["inputs"].append(m.d_input((dep["txid"], dep["index"]), dep["value"], run.w.root(acct, 1), NONE, "sweep"))
        bad["outputs"][0]["value"] += dep["value"]
        run.adversarial("sweep of a deposit at unbound A1 (all inputs unspent)", bad, "script", "W2 (input 0 stale after mutation)")
    return go


def key_reuse_check(run):
    """Signing log: the spent generation refuses a second digest (local, wallet-enforced)."""
    w = run.w
    if w.step("keyreuse"):
        return
    spent = w.step("signed/4")
    other = copy(spent)
    other["outputs"][1]["value"] -= 1
    try:
        w.sign(MAIN, 4, other, w.root(MAIN, 5))
        outcome = "SIGNED - FAILURE"
    except KeyReuseError as e:
        outcome = f"refused: {e}"
    same = copy(spent)
    digest_before = w.journal.record(MAIN, 4)["digest"]
    w.sign(MAIN, 4, same, w.root(MAIN, 5))  # the same digest: identical witness, nothing new revealed
    identical = same["inputs"][0]["d_args"] == spent["inputs"][0]["d_args"]
    w.done("keyreuse", {"second_digest": outcome, "same_digest_identical_witness": identical, "digest": digest_before})
    log_event("keyreuse", w.step("keyreuse"))
    if not outcome.startswith("refused") or not identical:
        raise RuntimeError("journal check failed")
    resubmit = w.submit("rebroadcast of the logged g4 payment (already confirmed)", same, False)
    w.done("rebroadcast", resubmit.get("node"))


def conflicting_and_double_spend(run, late):
    w = run.w
    if w.step("adv/double spend of a swept deposit"):
        return
    swept = w.step("signed/5")
    run.adversarial("double spend of a swept deposit", m.transaction([swept["inputs"][1]], [m.output(LATE_DEPOSIT - 30_000_000, ATTACKER_SCRIPT)]),
                    "UTXO", "input already spent")
    run.adversarial("replay of the confirmed g5 sweep", swept, "UTXO", "inputs already spent")
    conflicting_sweep(run)


def conflicting_sweep(run):
    """Two sweeps of the same live UTXO: the genuine one enters the mempool,
    the conflicting one (genuine witness, different deposit set) arrives next."""
    w = run.w
    key = "conflict"
    if w.step(key):
        return
    deps = run.deposits("conflict", [3, 4])
    live = w.step("live")
    fee = w.fee_for("conflict", run.spend_tx(MAIN, live, deps[:1], 0))
    genuine = run.spend_tx(MAIN, live, deps[:1], fee)
    w.sign(MAIN, live["g"], genuine, w.root(MAIN, live["g"] + 1))
    rival = copy(genuine)
    rival["inputs"][1] = m.d_input((deps[1]["txid"], deps[1]["index"]), deps[1]["value"], w.root(MAIN, 4), deps[1]["lineage"], "sweep")
    r1 = run.broadcast("sweep: genuine member of a conflicting pair", genuine)
    r2 = w.submit("ADV:conflicting sweep of the same live UTXO", rival, False, note="mempool double spend / Lamport")
    txid = r1["node"]["txid"]
    u = run.confirm("conflict genuine", txid, 0, w.script(MAIN, live["g"] + 1, live["lineage"]), live["C"])
    w.done(f"signed/{live['g']}", genuine)
    w.done("live", dict(live, g=live["g"] + 1, txid=txid, index=0, value=u["value"]))
    w.done(key, {"genuine": r1["node"], "rival": r2.get("node"), "rival_local": r2.get("local_inputs"),
                 "unswept": f"{deps[1]['txid']}:{deps[1]['index']}"})
    w.done("conflict/leftover", deps[1:])


def unbound_deposit(run, acct):
    """A deposit at A1 (unbound) cannot be swept: W2. Input 0 carries the
    previous generation's published spend (stale), so only the deposit's
    verdict matters; the local run attributes each input."""
    w = run.w
    name = "sweep of a deposit at unbound A1"
    if w.step("adv/" + name):
        return
    dep = run.deposits(f"unbound A1 (account {acct})", [1], KAS // 2, acct=acct, lineage=NONE.hex())[0]
    live = w.step(live_key(acct))
    tx = copy(w.step(signed_key(acct, live["g"] - 1)))
    tx["inputs"].append(m.d_input((dep["txid"], dep["index"]), dep["value"], w.root(acct, 1), NONE, "sweep"))
    run.adversarial(name, tx, "script", "W2 (input 0 stale)")


# ------------------------------------------------------------ owner-signed violations
# Each burns one sacrificial lineage: its live key signs exactly one invalid digest.

def sacrificial(run):
    cases = [
        (101, "fork: two outputs continue C (owner-signed)", "X3", fork),
        (102, "genesis covenant on the payment output (owner-signed)", "X5", covenant_on_payment),
        (103, "successor to a foreign root (owner-signed)", "X6", foreign_successor),
        (104, "fee above MAX_FEE (owner-signed)", "fee cap", over_fee),
    ]
    for acct, name, rule, build in cases:
        if run.w.step("adv/" + name):
            continue
        boot = run.bootstrap(acct, SACRIFICE_A0, f"sacrifice{acct}")
        live = {k: boot[k] for k in ("g", "txid", "index", "value", "lineage", "C")}
        tx = build(run, acct, live)
        run.w.sign(acct, live["g"], tx, run.w.root(acct, live["g"] + 1))
        run.adversarial(name, tx, "script", rule)
    genesis_without_covenant(run)


def fork(run, acct, live):
    half = (live["value"] - 30_000_000) // 2
    s = run.w.script(acct, 3, live["C"])
    return m.transaction([run.live_input(acct, live)], [m.output(half, s, live["C"], 0), m.output(half, s, live["C"], 0)])


def covenant_on_payment(run, acct, live):
    inp = run.live_input(acct, live)
    succ = m.output(live["value"] - 30_000_000 - KAS // 2, run.w.script(acct, 3, live["C"]), live["C"], 0)
    pay = m.output(KAS // 2, run.funder)
    pay = m.output(pay["value"], pay["script_hex"], m.covenant_id(live["txid"], live["index"], [(1, pay)]), 0)
    return m.transaction([inp], [succ, pay])


def foreign_successor(run, acct, live):
    s = run.w.t.script_hex(run.w.root(acct + 1000, 3), live["C"])
    return m.transaction([run.live_input(acct, live)], [m.output(live["value"] - 30_000_000, s, live["C"], 0)])


def over_fee(run, acct, live):
    s = run.w.script(acct, 3, live["C"])
    return m.transaction([run.live_input(acct, live)], [m.output(live["value"] - 60_000_000, s, live["C"], 0)])


def genesis_without_covenant(run):
    """Owner-signed S-A with no genesis: A0 key spent on a no-covenant output (A31a)."""
    w = run.w
    name = "bootstrap without genesis covenant (owner-signed, A31a)"
    if w.step("adv/" + name):
        return
    acct = 105
    a0_script = w.script(acct, 0, NONE)
    a0 = w.step("sacrifice105/a0") or {"txid": w.fund([(a0_script, SACRIFICE_A0)], "sacrifice105 A0"), "value": SACRIFICE_A0}
    w.done("sacrifice105/a0", a0)
    tx = run.genesis_tx(acct, a0, 30_000_000, covenant=False)
    w.sign(acct, 0, tx, w.root(acct, 1))
    run.adversarial(name, tx, "script", "S-A: started != none")
    log_event("sacrificial-done", {"a0": dnet("address", a0_script)["address"]})
