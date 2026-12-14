"""Writes results/testnet-summary.md from results/testnet-log.jsonl (node evidence only).

    python -I -B summarize.py
"""
import json
from pathlib import Path

RESULTS = Path(__file__).resolve().parent / "results"


def events():
    return [json.loads(line) for line in (RESULTS / "testnet-log.jsonl").read_text().splitlines()]


def kas(sompi):
    return f"{sompi / 1e8:.5f}"


def category(error):
    if "covenants error" in error or "covenant field but transaction version" in error:
        return "consensus (covenant / in-isolation)"
    if "script units exceeded" in error:
        return "script: compute budget exhausted (harness budget, not the rule)"
    if "verification failed" in error:
        return "script (contract rule)"
    if "orphan" in error or "already accepted" in error:
        return "UTXO (input missing/spent)"
    if "mass" in error:
        return "mempool/consensus mass limit"
    return "other"


def main():
    evs = events()
    confirmed = {e["txid"]: e for e in evs if e["kind"] == "confirmed"}
    start = next(e for e in evs if e["kind"] == "start")
    lines = ["# Design D testnet-10 run: node evidence", "",
             f"Artifact sha256 `{start['artifact_sha256']}`. Node at start: "
             f"{start['info']['node']['server_version']} {start['info']['node']['network_id']}, synced "
             f"{start['info']['node']['is_synced']}, virtual DAA {start['info']['node']['virtual_daa_score']}.", "",
             "## Accepted transactions", "",
             "| step | txid | inputs | size | compute | transient (norm) | storage | fee KAS | min fee KAS | accepted in block DAA | confirmations (DAA) when checked |",
             "|---|---|---|---|---|---|---|---|---|---|---|"]
    for e in evs:
        if e["kind"] == "submit" and e.get("node", {}).get("accepted"):
            c = confirmed.get(e["node"]["txid"], {})
            ms = e["mass"]
            lines.append(f"| {e['name']} | `{e['node']['txid']}` | {len(e['local_inputs'])} | {ms['size']} | {ms['compute']} | "
                         f"{ms['transient']} ({ms['transient_normalized']}) | {ms['storage']} | {kas(ms['fee_paid'])} | "
                         f"{kas(ms['minimum_fee'])} | {c.get('block_daa_score', 'child accepted')} | {c.get('confirmations_daa', '-')} |")
    lines += ["", "## Funding transactions (funder P2PK, accepted)", ""]
    lines += [f"- {e['label']}: `{e['node']['txid']}` fee {kas(e['fee'])}" for e in evs if e["kind"] == "fund"]
    lines += ["", "## Rejected transactions (node verdict, verbatim reason)", "",
              "| test | local per-input verdict | node category | node reason |", "|---|---|---|---|"]
    for e in evs:
        if e["kind"] == "submit" and e.get("node") and not e["node"].get("accepted"):
            err = e["node"]["error"].replace("RPC Server (remote error) -> ", "")
            lines.append(f"| {e['name'].removeprefix('ADV:')} | {e['local_inputs']} | {category(err)} | {err[:220]} |")
    accepted_unexpectedly = [e["name"] for e in evs if e["kind"] == "submit" and e.get("expect_accept") is False
                             and e.get("node", {}).get("accepted")]
    lines += ["", f"Adversarial transactions accepted by the node: {accepted_unexpectedly or 'none'}."]
    (RESULTS / "testnet-summary.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines[-3:]))


if __name__ == "__main__":
    main()
