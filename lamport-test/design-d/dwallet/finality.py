"""Rule E: when an output is provably final, so a key may depend on it (R7).

A sweep signs over its deposits. If a deposit is reorganized out after the
sweep is signed, the signed sweep can never confirm, and the live key cannot
sign anything else without being reused: the vault is stranded at that
generation. So no key signs over an output that a node could still undo. The
same rule decides when spent generations roll off the journal (settle).

On every configured node (the chain plus any witnesses), in this order:
  E0  GetServerInfo: the expected network, synced, UTXO index enabled;
  E1  GetBlockDagInfo.pruningPointHash, then GetBlock(hash).header.daaScore = P,
      read BEFORE the UTXO set;
  E2  GetUtxosByAddresses: the outpoint is unspent with the expected script,
      amount and covenant id;
  E3  its blockDaaScore < P (strict).
  E4  every node returns an identical entry; each node checks E3 against its
      own P (a lagging node is only more conservative). Any error, missing
      field or disagreement refuses the whole batch.
  E5  outpoints are canonical (lower-case 64-hex txid, integer index) and
      unique in the batch and among this account's pending transactions;
      checked before any node is asked.

Why E3 proves the output can no longer be undone at that node
(kaspa-consensus 2.1.0): a UTXO-index entry's blockDaaScore is the DAA score of
the chain block that accepted it (pipeline/virtual_processor/processor.rs:448),
or the virtual's when only the virtual has merged it (:571), which exceeds P.
DAA score strictly increases along the selected chain (processes/difficulty.rs:29),
so the accepting block is a chain ancestor of the pruning point. The pruning
point is a chain ancestor of the finality point (processor.rs:377-384), and the
virtual never selects a chain without its finality point (processor.rs:1013).
The pruning point only advances along the chain, so a P read before the UTXOs
is still on the chain those UTXOs come from.

Cost: the pruning point trails the tip by 1,080,000 blue score and moves once
per 432,000 (processes/pruning.rs), so an output becomes eligible about 30-42 h
after acceptance at 10 BPS; on testnet-10, 39 h was observed. Assumptions:
the finality rule holds network-wide, and at least one configured node is honest.
"""
import re

HEX32 = re.compile(r"^[0-9a-f]{64}$")
REQUIRED = ("network_id", "is_synced", "has_utxo_index", "pruning_point_daa_score", "utxos")


class NotFinalError(Exception):
    """An output is not provably final on every configured node: nothing is signed."""


def canonical(record):
    """(txid, index) of an outpoint record; NotFinalError if malformed (E5)."""
    txid, index = record.get("txid"), record.get("index")
    if not isinstance(txid, str) or not HEX32.match(txid):
        raise NotFinalError(f"E5: malformed txid {txid!r}")
    if not isinstance(index, int) or isinstance(index, bool) or not 0 <= index < 2 ** 32:
        raise NotFinalError(f"E5: malformed output index {index!r}")
    return txid, index


def unique_points(records, claimed=frozenset()):
    """E5: canonical outpoints, none repeated and none claimed by a pending transaction."""
    seen = set()
    for record in records:
        point = canonical(record)
        if point in seen or point in claimed:
            raise NotFinalError(f"E5: {point[0]}:{point[1]} appears twice or is an input of a pending transaction")
        seen.add(point)
    return seen


def _node_view(node, scripts):
    """E0/E1/E2 from one node: (P, {outpoint: entry})."""
    try:
        answer = node.evidence(scripts)
        missing = [k for k in REQUIRED if k not in answer]
        if missing:
            raise NotFinalError(f"E0/E1: the node's answer lacks {missing}")
        if answer["network_id"] != node.network or not answer["is_synced"] or not answer["has_utxo_index"]:
            raise NotFinalError(f"E0: node not usable: network {answer['network_id']}, synced "
                                f"{answer['is_synced']}, UTXO index {answer['has_utxo_index']}")
        entries = {(u["txid"], u["index"]): u for u in answer["utxos"]}
        return answer["pruning_point_daa_score"], entries
    except NotFinalError:
        raise
    except Exception as error:  # unavailable, no history, malformed answer: fail closed
        raise NotFinalError(f"E0/E1: the node gave no usable evidence: {error!r}") from error


def _expected(entry, want, point):
    """E2: the entry is the output the wallet means (script, value, and the
    covenant id when the wallet names one)."""
    label = f"{point[0]}:{point[1]}"
    if entry is None:
        raise NotFinalError(f"E2: {label} is not in the UTXO set")
    for field in ("script_hex", "value", "covenant_id"):
        if field in want and entry.get(field) != want[field]:
            raise NotFinalError(f"E2: {label} has {field} {entry.get(field)!r}, expected {want[field]!r}")


def _final_everywhere(point, want, views):
    """E2 on the first node's entry, then E4 and E3 on every node."""
    first = views[0][1].get(point)
    _expected(first, want, point)
    for p_daa, entries in views:
        if entries.get(point) != first:
            raise NotFinalError(f"E4: nodes disagree about {point[0]}:{point[1]}")
        if not first["block_daa_score"] < p_daa:
            raise NotFinalError(f"E3: {point[0]}:{point[1]} is not below the pruning point "
                                f"(DAA {first['block_daa_score']} >= {p_daa})")


def require_final(nodes, outputs):
    """Every output {txid, index, script_hex, value[, covenant_id]} is final on every node (E0-E4)."""
    if not outputs:
        return
    if not nodes:
        raise NotFinalError("E4: no node configured")
    wanted = {canonical(o): o for o in outputs}
    views = [_node_view(node, sorted({o["script_hex"] for o in outputs})) for node in nodes]
    for point, want in wanted.items():
        _final_everywhere(point, want, views)
