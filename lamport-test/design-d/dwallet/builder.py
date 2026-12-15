"""Deterministic Design D transactions.

The same chain state and the same intent always give the same transaction,
so the same signing digest: version 1, lock time 0, no payload, sequence 0,
live vault at input 0, swept deposits in (txid, index) order, successor at
output 0, payment at output 1, and a fee that is a pure function of the
transaction's shape (official mass calculator, offline). A wallet that has
to rebuild after a restart therefore reproduces the committed digest instead
of creating a second one.
"""
import json

from . import paths  # noqa: F401
import d_model as m  # noqa: E402

NONE = m.NONE
MAX_FEE = m.MAX_FEE
MIN_RELAY_SOMPI_PER_GRAM = 100  # 100,000 sompi/kg (mining/src/mempool/config.rs); node fee estimate agrees
FEE_MARGIN = 11 / 10            # minimum relay fee + 10 %, as the v5 wallet pays
PLACEHOLDER = (bytes(32 * 256), bytes(32 * 256))


class FeeCapError(Exception):
    """The transaction cannot pay its minimum relay fee within MAX_FEE."""


class InsufficientFundsError(Exception):
    """The inputs do not cover the payment and the fee."""


class MassLimitError(Exception):
    """The transaction exceeds a block mass limit."""


def capped_fee(minimum: int) -> int:
    if minimum > MAX_FEE:
        raise FeeCapError(f"minimum fee {minimum} exceeds MAX_FEE {MAX_FEE}")
    return min(-(-int(minimum * FEE_MARGIN) // 1000) * 1000, MAX_FEE)


def canonical(deposits):
    """Deposits in (txid, index) order; a repeated outpoint is refused."""
    ordered = sorted(deposits, key=lambda d: (d["txid"], d["index"]))
    points = [(d["txid"], d["index"]) for d in ordered]
    if len(set(points)) != len(points):
        raise ValueError("a deposit outpoint is listed twice")
    return ordered


def genesis_tx(keys, account: int, a0, fee: int, covenant=True):
    """S-A: A0 (no covenant) -> output 0 = D(root 1, 0) starting the lineage."""
    inp = m.d_input((a0["txid"], a0["index"]), a0["value"], keys.root(account, 0), NONE, "spend")
    out = m.output(a0["value"] - fee, keys.script(account, 1, NONE))
    if covenant:
        out = m.output(out["value"], out["script_hex"], m.covenant_id(a0["txid"], a0["index"], [(0, out)]), 0)
    return m.transaction([inp], [out])


def spend_tx(keys, account: int, live, deposits, fee: int, payment=None):
    """S-B (live generation 1) or S-C: the live vault sweeps `deposits` and
    moves the rest, less `payment` (script_hex, value) and the fee, to the
    next generation, which is bound to the lineage."""
    inputs = [m.d_input((live["txid"], live["index"]), live["value"], keys.root(account, live["g"]), live["lineage"],
                        "spend", covenant=live["C"])]
    inputs += [m.d_input((d["txid"], d["index"]), d["value"], keys.root(account, d["g"]), d["lineage"], "sweep")
               for d in canonical(deposits)]
    paid = payment[1] if payment else 0
    total = sum(i["utxo_value"] for i in inputs)
    if total - fee - paid <= 0:
        raise InsufficientFundsError(f"inputs {total} do not cover payment {paid} and fee {fee}")
    outputs = [m.output(total - fee - paid, keys.script(account, live["g"] + 1, live["C"]), live["C"], 0)]
    if payment:
        outputs.append(m.output(paid, payment[0]))
    return m.transaction(inputs, outputs)


def probe(tx):
    """`tx` with placeholder witnesses: the same size and shape as signed."""
    shaped = m.transaction(json_copy(tx["inputs"]), json_copy(tx["outputs"]))
    for i, raw in enumerate(shaped["inputs"]):
        if raw.get("d_entry") == "spend":
            m.set_spend(shaped, i, PLACEHOLDER, NONE)
    return shaped


def fee_of(shape, preflight) -> int:
    """The fee `shape` requires, decided before signing: the minimum relay
    fee of its placeholder-witness dry run (size does not depend on witness
    contents; the probe's failing input commits a larger compute budget than
    the genuine spend, so its fee mass is an upper bound) plus 10 %, never
    above MAX_FEE. A shape over the cap or a block mass limit is refused, so
    no key is ever committed to a transaction that cannot be relayed."""
    mass = preflight(probe(shape))["mass"]
    if not mass["within_block_limits"]:
        raise MassLimitError(f"the transaction exceeds a block mass limit: {mass}")
    return capped_fee(mass["fee_mass"] * MIN_RELAY_SOMPI_PER_GRAM)


def priced(build, preflight):
    """build(fee) at the fee its own shape requires."""
    return build(fee_of(build(0), preflight))


def json_copy(value):
    return json.loads(json.dumps(value))
