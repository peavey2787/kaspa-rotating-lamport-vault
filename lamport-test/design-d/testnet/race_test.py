"""Conflicting-sweep race on testnet-10 (Design D, EXPERIMENTAL, TESTNET ONLY).

    python -I -B race_test.py              # resumable (state/disposable-race-chain.json)

A DISPOSABLE lineage (account 301) with its OWN random seed, journal and
chain state (state/disposable-race-*) signs two different spends of the same
live vault UTXO: one through the normal pending journal, the second through
`compromise_sign`, the only path that bypasses the journal. That path refuses any
wallet other than the disposable one and any account other than 301, and it
writes a durable COMPROMISED record (no secrets) before signing. After the
race the lineage's generations are settled (retired) in its journal; the
key is never used again. The normal wallet (state/seed.hex, journal.jsonl)
is not touched.
"""
import json
import subprocess
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_testnet import Run  # noqa: E402
from tn_wallet import ARTIFACT, DNET, KAS, STATE, dnet, log_event, m  # noqa: E402

DISPOSABLE = "disposable-race-"
ACCT = 301
A0_VALUE = 4 * KAS
PAYMENT = KAS
COMPROMISED = STATE / f"{DISPOSABLE}COMPROMISED.jsonl"
RETIRE_THROUGH = 10


class NotDisposableError(Exception):
    """compromise_sign was asked to sign for a non-disposable wallet or account."""


def compromise_sign(w, account, g, tx, next_root, compromised=COMPROMISED):
    """Second signature by a one-time key: deliberately compromises it.
    Only for the disposable race wallet and account; recorded before signing."""
    if w.prefix != DISPOSABLE or account != ACCT:
        raise NotDisposableError(f"refusing to compromise account {account} of wallet '{w.prefix}'")
    digest = m.digest(tx, w.t, 0)
    first = w.journal.record(account, g)
    with open(compromised, "a", encoding="utf-8") as f:
        f.write(json.dumps({"account": account, "generation": g, "first_digest": first and first["digest"],
                            "second_digest": digest.hex(), "status": "PERMANENTLY COMPROMISED"}) + "\n")
    witness = w.key(account, g).sign(digest)
    assert w.key(account, g).verify(digest, *witness)
    m.set_spend(tx, 0, witness, next_root)
    return digest


def submit_both(run, txs):
    """Starts both submissions at the same moment, each through its own resolver connection."""
    procs = []
    for label, tx in txs.items():
        path = STATE / f"{DISPOSABLE}race-{label}.json"
        path.write_text(json.dumps({"name": f"race {label}", "tx": tx}))
        procs.append((label, time.time(), subprocess.Popen([str(DNET), "submit", str(ARTIFACT), str(path)],
                                                           stdout=subprocess.PIPE, text=True)))
    results = {}
    for label, started, p in procs:
        out = json.loads(p.communicate()[0].strip().splitlines()[-1])
        out["started"], out["answered"] = started, time.time()
        log_event("submit", {"name": f"RACE: {label}", "expect_accept": None, "note": "conflicting spend of the same outpoint", **out})
        results[label] = out
    return results


def build_pair(run, live):
    """Two genuinely different spends of the same outpoint, each with a valid successor."""
    fee_a = run.w.fee_for("race/A", run.spend_tx(ACCT, live, [], 0))
    fee_b = run.w.fee_for("race/B", run.spend_tx(ACCT, live, [], 0, PAYMENT))
    a = run.spend_tx(ACCT, live, [], fee_a)
    b = run.spend_tx(ACCT, live, [], fee_b, PAYMENT)
    nxt = run.w.root(ACCT, live["g"] + 1)
    run.w.sign(ACCT, live["g"], a, nxt)
    compromise_sign(run.w, ACCT, live["g"], b, nxt)
    return {"A rotation": a, "B rotation + payment": b}


def independently_valid(run, txs):
    """Each transaction alone passes local validation, fee and mass checks (before any submission)."""
    report = {}
    for label, tx in txs.items():
        run.precheck(f"race {label}", tx)
        dry = run.w.submit(f"race {label}", tx, True, dry_run=True)
        report[label] = {"local_txid": dry["local_txid"], "local_inputs": dry["local_inputs"], "mass": dry["mass"],
                         "outpoint": f"{tx['inputs'][0]['prev_txid']}:{tx['inputs'][0]['prev_index']}"}
    outpoints = {r["outpoint"] for r in report.values()}
    ids = {r["local_txid"] for r in report.values()}
    if len(outpoints) != 1 or len(ids) != 2:
        raise RuntimeError(f"not a conflicting pair: {report}")
    log_event("race-precheck", report)
    return report


def settle(run, live, pre, results):
    """Which spend the DAG kept; the loser's outputs never appear; it cannot be resubmitted."""
    succ = run.w.script(ACCT, live["g"] + 1, live["C"])
    by_txid = {r["local_txid"]: label for label, r in pre.items()}
    deadline = time.time() + 300
    while time.time() < deadline:
        kept = [u for u in dnet("utxos", succ)["utxos"] if u["txid"] in by_txid]
        if kept:
            break
        time.sleep(3)
    if len(kept) != 1:
        raise RuntimeError(f"successor outputs after the race: {kept}")
    winner = by_txid[kept[0]["txid"]]
    loser = next(label for label in pre if label != winner)
    u = run.confirm(f"race winner {winner}", kept[0]["txid"], 0, succ, live["C"])
    time.sleep(30)
    later = dnet("utxos", succ, run.funder)
    loser_outputs = [x for x in later["utxos"] if x["txid"] == pre[loser]["local_txid"]]
    mempool = dnet("mempool", pre[loser]["local_txid"])
    resubmit = run.w.submit(f"RACE: loser {loser} resubmitted after the winner confirmed",
                            json.loads((STATE / f"{DISPOSABLE}race-{loser}.json").read_text())["tx"], False)
    outcome = {"winner": winner, "winner_txid": kept[0]["txid"], "winner_successor": u, "loser": loser,
               "loser_txid": pre[loser]["local_txid"], "loser_outputs_in_utxo_index": loser_outputs,
               "loser_in_mempool": mempool, "loser_resubmission": resubmit.get("node"),
               "submissions": {k: {"node_url": r.get("node_url"), "node": r.get("node"), "seconds": round(r["answered"] - r["started"], 2)}
                               for k, r in results.items()}}
    log_event("race-outcome", outcome)
    if loser_outputs or (resubmit.get("node") or {}).get("accepted"):
        raise RuntimeError(f"the losing spend left a trace: {outcome}")
    return outcome


def retire(run, live):
    run.w.journal.settle_through(ACCT, RETIRE_THROUGH, None,
                                 "disposable race lineage: generation key compromised; never use")
    run.w.done("race/COMPROMISED", {"account": ACCT, "generation": live["g"], "lineage": live["C"],
                                    "status": "PERMANENTLY COMPROMISED; lineage retired"})


def main():
    run = Run(DISPOSABLE)
    if run.w.step("race/outcome"):
        print(json.dumps(run.w.step("race/outcome"), indent=1))
        return
    live = run.bootstrap(ACCT, A0_VALUE, "race")
    if not run.w.step("race/submitted"):  # the pair goes out once; a rerun only settles
        log_event("race-start", {"live": live, "info": dnet("info")})
        txs = build_pair(run, live)
        pre = independently_valid(run, txs)
        run.w.done("race/submitted", {"pre": pre, "results": submit_both(run, txs)})
    pre, results = run.w.step("race/submitted")["pre"], run.w.step("race/submitted")["results"]
    outcome = settle(run, live, pre, results)
    retire(run, live)
    run.w.done("race/outcome", outcome)


if __name__ == "__main__":
    main()
