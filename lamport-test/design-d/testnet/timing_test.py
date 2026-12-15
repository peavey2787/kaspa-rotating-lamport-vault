"""Timed instantiation (S-A + S-B) and rotations on testnet-10 (Design D, TESTNET ONLY).

    python -I -B timing_test.py [account]      # default 401; each run needs an unused account

A fresh lineage (account 401 of the normal wallet; every key signs once,
through the pending journal) is instantiated and rotated ROTATIONS times. Each
phase is timed on this machine: construction (shape, fee probe, final tx),
Lamport signing (journal fsync, sign, verify), local validation
(the engine dry run), broadcast (connect + submit RPC until the node's
mempool answer) and confirmation (until the output appears in the node's
UTXO index, i.e. is accepted in a block; polled every POLL seconds).
Results: results/timing.jsonl.
"""
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from run_testnet import Run  # noqa: E402
from tn_wallet import KAS, MAX_FEE, NONE, RESULTS, dnet, log_event, m  # noqa: E402

ACCT = int(sys.argv[1]) if len(sys.argv) > 1 else 401
A0_VALUE = 3 * KAS
ROTATIONS = 3
POLL = 0.5


def clock(fn):
    start = time.perf_counter()
    value = fn()
    return value, time.perf_counter() - start


def construct(run, name, build):
    def go():
        return build(run.w.fee_for(name, build(0)))
    return clock(go)


def validate(run, name, tx):
    dry, seconds = clock(lambda: run.w.submit(name, tx, True, dry_run=True))
    ms = dry["mass"]
    if not dry["local_accept"] or not ms["minimum_fee"] <= ms["fee_paid"] <= MAX_FEE:
        raise RuntimeError(f"{name} fails local validation: {dry}")
    return dry, seconds


def broadcast(run, name, tx):
    r, seconds = clock(lambda: run.w.submit(name, tx, True))
    if not r.get("node", {}).get("accepted"):
        raise RuntimeError(f"{name} rejected: {r}")
    return r, seconds


def until_in_block(run, txid, script):
    """Seconds from now until (txid, 0) appears in the UTXO index."""
    start = time.perf_counter()
    while time.perf_counter() - start < 300:
        for u in dnet("utxos", script)["utxos"]:
            if u["txid"] == txid and u["index"] == 0:
                return u, time.perf_counter() - start
        time.sleep(POLL)
    raise TimeoutError(txid)


def signed(run, name, g, build, next_root):
    """Constructs, signs, validates and broadcasts one spend; returns phase times."""
    tx, t_build = construct(run, name, build)
    _, t_sign = clock(lambda: run.w.sign(ACCT, g, tx, next_root))
    dry, t_valid = validate(run, name, tx)
    r, t_cast = broadcast(run, name, tx)
    return r["node"]["txid"], tx, {
        "construction_s": t_build, "lamport_signing_s": t_sign, "local_validation_s": t_valid,
        "local_validation_engine_ms": dry["timing_ms"]["build_and_validate"],
        "broadcast_to_mempool_s": t_cast, "of_which_connect_ms": r["timing_ms"]["connect"],
        "of_which_submit_rpc_ms": r["timing_ms"]["submit_to_mempool_answer"], "node": r["node_url"]}


def record(kind, data):
    RESULTS.mkdir(exist_ok=True)
    with open(RESULTS / "timing.jsonl", "a", encoding="utf-8") as f:
        f.write(json.dumps({"kind": kind, **data}) + "\n")
    log_event("timing-" + kind, data)


def instantiate(run):
    a0_script = run.w.script(ACCT, 0, NONE)
    (a0_txid, t_fund) = clock(lambda: run.w.fund([(a0_script, A0_VALUE)], "timing A0"))
    a0 = {"txid": a0_txid, "value": A0_VALUE}
    start = time.perf_counter()
    txa, sa, pa = signed(run, "timing/S-A genesis", 0, lambda fee: run.genesis_tx(ACCT, a0, fee), run.w.root(ACCT, 1))
    C = sa["outputs"][0]["covenant_id"]
    value = sa["outputs"][0]["value"]
    bind_in = m.d_input((txa, 0), value, run.w.root(ACCT, 1), NONE, "spend", covenant=C)
    txb, _, pb = signed(run, "timing/S-B bind", 1, lambda fee: m.transaction(
        [bind_in], [m.output(value - fee, run.w.script(ACCT, 2, C), C, 0)]), run.w.root(ACCT, 2))
    u, t_conf = until_in_block(run, txb, run.w.script(ACCT, 2, C))
    if u["covenant_id"] != C:
        raise RuntimeError(f"S-B output carries {u['covenant_id']}")
    total = time.perf_counter() - start
    record("instantiation", {"A0_funding_to_in_block_s": t_fund, "S-A": dict(pa, txid=txa), "S-B": dict(pb, txid=txb),
                             "S-B_broadcast_to_in_block_s": t_conf, "total_start_to_S-B_in_block_s": total,
                             "block_daa_score": u["block_daa_score"], "covenant_id": C})
    return {"g": 2, "txid": txb, "index": 0, "value": u["value"], "lineage": C, "C": C}


def rotate(run, live):
    start = time.perf_counter()
    nxt = live["g"] + 1
    txid, _, phases = signed(run, f"timing/rotation g{live['g']}->g{nxt}", live["g"],
                             lambda fee: run.spend_tx(ACCT, live, [], fee), run.w.root(ACCT, nxt))
    u, t_conf = until_in_block(run, txid, run.w.script(ACCT, nxt, live["C"]))
    if u["covenant_id"] != live["C"]:
        raise RuntimeError(f"successor carries {u['covenant_id']}")
    record("rotation", dict(phases, txid=txid, generation=live["g"], broadcast_to_in_block_s=t_conf,
                            total_start_to_in_block_s=time.perf_counter() - start, block_daa_score=u["block_daa_score"]))
    return dict(live, g=nxt, txid=txid, value=u["value"])


def main():
    run = Run()
    if run.w.journal.record(ACCT, 0):
        raise SystemExit(f"account {ACCT} already used; choose a fresh account for a new timing run")
    live = instantiate(run)
    for _ in range(ROTATIONS):
        live = rotate(run, live)
    run.w.done(f"timing/live {ACCT}", live)


if __name__ == "__main__":
    main()
