"""Covenant merge experiments on testnet-10 (Design D, EXPERIMENTAL, TESTNET ONLY).

    python -I -B merge_tests.py            # resumable (state/chain.json, steps "merge/...")

Consensus (kaspa-txscript covenants.rs, CovenantsContext::from_tx) limits
neither the number of inputs nor of outputs that carry one covenant id; it
only checks that a binding which does not continue its authorizing input's
covenant hashes as a genesis. Merge and fork restrictions are therefore the
contract's own (requireSingleContinuation: X2-X4, sweep: W1-W3).

A second UTXO carrying the same id can be made only by a multi-output
genesis group, which an ordinary P2PK input may authorize. Here the funder
does exactly that: genesis group G puts four outputs at unbound Design D
addresses (sacrificial accounts 201-204); each is then bound by its own S-B,
giving four live Design D vaults that all carry G. Each owner-signed merge or
split attempt spends one of those generations' one-time keys on exactly one
(invalid) digest, so the pending journal is never bypassed.
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_testnet import SECOND, Run, live_key  # noqa: E402
from tn_wallet import KAS, NONE, STATE, dnet, log_event, m  # noqa: E402

VAULTS = (201, 202, 203, 204)
VAULT_VALUE = 2 * KAS
CONTROL_VALUE = KAS // 2


def cov(run, label, spec, expect_accept, confirm=None):
    """Submits a funder-signed covenant transaction (dnet cov) built from
    spec(), evaluated only if the step is not done yet; an accepted one is
    confirmed at output `confirm` = (index, script) with its covenant id."""
    key = "merge/" + label
    if run.w.step(key):
        return run.w.step(key)
    path = STATE / "cov-spec.json"
    path.write_text(json.dumps(spec()))
    r = dnet("cov", STATE / "funder.key", path)
    log_event("cov", {"name": label, "expect_accept": expect_accept, **r})
    accepted = r.get("node", {}).get("accepted")
    if accepted is not expect_accept:
        raise RuntimeError(f"{label}: node answer {r.get('node')} but expected accepted={expect_accept}")
    if confirm:
        index, script = confirm
        r["confirmed"] = run.confirm(label, r["node"]["txid"], index, script, r["outputs"][index]["covenant_id"])
    run.w.done(key, r)
    return r


def genesis(run):
    """One funder input authorizes three genesis groups: G (four unbound Design D
    outputs), GB (two funder outputs) and GC (one funder output)."""
    outs = [{"script_hex": run.w.script(a, 1, NONE), "value": VAULT_VALUE, "group": 0, "auth": 0} for a in VAULTS]
    outs += [{"funder": True, "value": CONTROL_VALUE, "group": g, "auth": 0} for g in (1, 1, 2)]
    return cov(run, "genesis groups G, GB, GC", lambda: {"outputs": outs}, True, (0, outs[0]["script_hex"]))


def funder_utxo(run, txid, index):
    for u in dnet("utxos", run.funder)["utxos"]:
        if u["txid"] == txid and u["index"] == index:
            return u
    raise RuntimeError(f"funder output {txid}:{index} not found")


def consensus_controls(run, gen):
    """Funder (P2PK) merges: consensus alone judges, no Design D script runs."""
    txid = gen["node"]["txid"]
    gb = gen["outputs"][4]["covenant_id"]
    same = cov(run, "control: P2PK merge of two inputs carrying GB", lambda: {
        "inputs": [funder_utxo(run, txid, 4), funder_utxo(run, txid, 5)],
        "outputs": [{"funder": True, "value": 2 * CONTROL_VALUE, "covenant_id": gb, "auth": 0}]}, True, (0, run.funder))
    diff = cov(run, "control: P2PK merge of GB and GC inputs into GB", lambda: {
        "inputs": [funder_utxo(run, same["node"]["txid"], 0), funder_utxo(run, txid, 6)],
        "outputs": [{"funder": True, "value": 3 * CONTROL_VALUE, "covenant_id": gb, "auth": 0}]}, True, (0, run.funder))
    return funder_utxo(run, diff["node"]["txid"], 0)


def bind(run, gen, acct, index):
    """S-B on a genesis-G output: a live Design D vault (generation 2) carrying G."""
    key = f"merge/vault {acct}"
    if run.w.step(key):
        return run.w.step(key)
    G = gen["outputs"][0]["covenant_id"]
    inp = m.d_input((gen["node"]["txid"], index), VAULT_VALUE, run.w.root(acct, 1), NONE, "spend", covenant=G)

    def shape(fee):
        return m.transaction([inp], [m.output(VAULT_VALUE - fee, run.w.script(acct, 2, G), G, 0)])

    tx = shape(run.w.fee_for(f"merge/S-B {acct}", shape(0)))
    run.w.sign(acct, 1, tx, run.w.root(acct, 2))
    r = run.broadcast(f"merge: S-B binds genesis-G output {index} (account {acct})", tx)
    u = run.confirm(f"merge S-B {acct}", r["node"]["txid"], 0, run.w.script(acct, 2, G), G)
    live = {"g": 2, "txid": r["node"]["txid"], "index": 0, "value": u["value"], "lineage": G, "C": G}
    run.w.done(key, live)
    return live


def owner_signed(run, acct, live, name, other_inputs, outputs, rule):
    """The live G vault of `acct` signs one invalid digest (its only signature)."""
    if run.w.step("adv/" + name):
        return
    tx = m.transaction([run.live_input(acct, live)] + other_inputs, outputs)
    run.w.sign(acct, live["g"], tx, run.w.root(acct, live["g"] + 1))
    run.adversarial(name, tx, "script", rule)


def lineage2_sweep_input(run):
    """The real lineage-2 live vault as a sweep input (no key of lineage 2 is used)."""
    l2 = run.w.step(live_key(SECOND))
    return l2, m.d_input((l2["txid"], l2["index"]), l2["value"], run.w.root(SECOND, l2["g"]), l2["C"], "sweep", covenant=l2["C"])


def merge_attempts(run, vaults):
    a, b, c, d = (vaults[x] for x in VAULTS)
    G = a["C"]
    fee = 20_000_000  # within MAX_FEE and above every shape's minimum (two-input minimum 0.148 KAS)
    b_sweep = m.d_input((b["txid"], b["index"]), b["value"], run.w.root(202, 2), G, "sweep", covenant=G)
    owner_signed(run, 201, a, "merge: two live vaults carrying the same id G into one continuation", [b_sweep],
                 [m.output(a["value"] + b["value"] - fee, run.w.script(201, 3, G), G, 0)], "X2 OpCovInputCount(G) == 1")
    l2, l2_in = lineage2_sweep_input(run)
    owner_signed(run, 202, b, "merge: live G vault absorbs the lineage-2 live vault (different ids)", [l2_in],
                 [m.output(b["value"] + l2["value"] - fee, run.w.script(202, 3, G), G, 0)],
                 "W3 on input 1: OpInputCovenantId(0) != lineage 2")
    owner_signed(run, 203, c, "merge: G and lineage-2 vaults in one tx, both continuing", [l2_in],
                 [m.output(c["value"] - fee, run.w.script(203, 3, G), G, 0),
                  m.output(l2["value"], run.w.script(SECOND, l2["g"] + 1, l2["C"]), l2["C"], 1)],
                 "input 0: requireNoCovenant(1); input 1: W3")
    half = (d["value"] - fee) // 2
    owner_signed(run, 204, d, "split: live G vault continues G into two outputs", [],
                 [m.output(half, run.w.script(204, 3, G), G, 0), m.output(half, run.w.script(204, 3, G), G, 0)],
                 "X3 OpCovOutputCount(G) == 1")


def forged_duplicates(run, control_utxo):
    """Attempts to create a second UTXO carrying the real lineage-2 id."""
    l2 = run.w.step(live_key(SECOND))
    at_live_address = run.w.script(SECOND, l2["g"], l2["C"])
    cov(run, "forge: plain input authorizes an output claiming lineage-2 id", lambda: {
        "outputs": [{"script_hex": at_live_address, "value": KAS, "covenant_id": l2["C"], "auth": 0}]}, False)
    cov(run, "forge: GB-carrying input authorizes an output claiming lineage-2 id", lambda: {
        "inputs": [control_utxo],
        "outputs": [{"script_hex": at_live_address, "value": control_utxo["value"], "covenant_id": l2["C"], "auth": 0}]}, False)


def final_state(run, vaults):
    """No invalid transaction left a trace: the G vaults and lineage 2 are untouched."""
    l2 = run.w.step(live_key(SECOND))
    scripts = [run.w.script(a, 2, v["C"]) for a, v in vaults.items()] + [run.w.script(SECOND, l2["g"], l2["C"])]
    scripts += [run.w.script(a, 3, v["C"]) for a, v in vaults.items()] + [run.w.script(SECOND, l2["g"] + 1, l2["C"])]
    r = dnet("utxos", *scripts)
    found = sorted((u["txid"], u["index"], u["covenant_id"], u["value"]) for u in r["utxos"])
    expected = sorted([(v["txid"], 0, v["C"], v["value"]) for v in vaults.values()] + [(l2["txid"], l2["index"], l2["C"], l2["value"])])
    log_event("merge-final-state", {"virtual_daa_score": r["virtual_daa_score"], "utxos": found, "as_expected": found == expected})
    if found != expected:
        raise RuntimeError(f"unexpected UTXO set after the merge attempts: {found}")


def main():
    run = Run()
    log_event("merge-start", {"info": dnet("info")})
    gen = genesis(run)
    control_utxo = consensus_controls(run, gen)
    vaults = {acct: bind(run, gen, acct, i) for i, acct in enumerate(VAULTS)}
    merge_attempts(run, vaults)
    forged_duplicates(run, control_utxo)
    final_state(run, vaults)
    log_event("merge-finish", {})


if __name__ == "__main__":
    main()
