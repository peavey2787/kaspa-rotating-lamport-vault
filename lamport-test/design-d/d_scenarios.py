"""Design D adversarial transactions (DESIGN-D.md section 5).

Every record is one whole transaction with the expected outcome of the
covenant rules (CovenantsContext::from_tx: "ok" or the consensus error name)
and, when those pass, of every input's script. `rule` names the contract or
consensus rule expected to decide the case. A witness is always a genuine
Lamport signature over the digest of the transaction as built at signing
time, unless the case says otherwise; mutations after signing are explicit.
"""
import json

import d_model as m
from d_model import KAS, MAX_FEE, NONE

LIVE = 5               # live generation; generations 2..5 are lineage-bound
FEE = 20_000_000       # fee paid by ordinary cases (0.2 KAS)
GENESIS_MISMATCH = "do not correspond to the expected genesis hashing"  # CovenantsError::WrongGenesisCovenantId
AUTH_OUT_OF_BOUNDS = "is out of bounds"                                 # CovenantsError::AuthInputOutOfBounds
LIVE_VALUE = 10 * KAS
DEPOSIT = 1 * KAS
PAYMENT = 2 * KAS
PAYMENT_SCRIPT = m.baseline.PAYMENT_SCRIPT
ORDINARY_SCRIPT = m.baseline.ORDINARY_SCRIPT
NOT_EXECUTED = {
    "A26": "wallet refusal of a second digest: a wallet rule, tested by dwallet/test_dwallet.py",
    "A27_consensus": "at most one of two conflicting transactions confirms: UTXO-set double-spend rule, needs a node",
    "A28": "double-spend of an already-swept deposit: UTXO-set rule, needs a node",
    "tx_version_0": "consensus rejects covenant bindings in a version-0 tx (CovenantBindingInV0, in-isolation rule) "
                    "before scripts run; neither the debugger nor dvault runs in-isolation rules",
}


def copy(tx):
    return json.loads(json.dumps(tx))


def rec(name, tx, inputs=None, covenant="ok", rule="", group="matrix"):
    return {"name": name, "group": group, "rule": rule, "tx": tx,
            "expect": {"covenant_rules": covenant, "inputs": inputs or []}}


class World:
    def __init__(self):
        self.t = m.Template()
        self.keys = {g: m.Key(f"generation/{g}") for g in range(LIVE + 2)}
        self.attacker = m.Key("attacker")
        self.funding = ("a0" * 32, 0)
        self.genesis_out = m.output(20 * KAS - FEE, self.script(1, NONE))
        self.C = m.covenant_id(self.funding[0], 0, [(0, self.genesis_out)])
        self.foreign = m.covenant_id("ee" * 32, 0, [(0, m.output(KAS, ORDINARY_SCRIPT))])
        self.inbox = m.Inbox()

    def root(self, g):
        return self.keys[g].root

    def script(self, g, lineage):
        return self.t.script_hex(self.root(g), lineage)

    def live(self, entry="spend"):
        return m.d_input(("c5" * 32, 0), LIVE_VALUE, self.root(LIVE), self.C, entry, covenant=self.C)

    def deposit(self, g, n=0, value=DEPOSIT, lineage=None, covenant=None):
        txid = f"{0xd0 + g:02x}{n:02x}" * 16
        return m.d_input((txid, 0), value, self.root(g), self.C if lineage is None else lineage, covenant=covenant)

    def inbox_deposit(self, n=0, value=DEPOSIT, lineage=None):
        """A deposit at the lineage's reusable inbox address (d-inbox.sil)."""
        return m.inbox_input(self.inbox, (f"1b{n:02x}" * 16, 0), value, self.C if lineage is None else lineage)

    def successor(self, value, g=LIVE + 1, lineage=None, covenant="C"):
        cov = self.C if covenant == "C" else covenant
        return m.output(value, self.script(g, self.C if lineage is None else lineage), cov, 0)

    def sweep(self, deposits=(), payment=0, fee=FEE):
        """Live vault at input 0 sweeping `deposits`, signed by the live key."""
        inputs = [self.live()] + list(deposits)
        total = sum(i["utxo_value"] for i in inputs)
        outputs = [self.successor(total - fee - payment)]
        if payment:
            outputs.append(m.output(payment, PAYMENT_SCRIPT))
        return m.transaction(inputs, outputs)

    def sign(self, tx, g=LIVE, index=0, next_root=None, key=None):
        key = key or self.keys[g]
        return m.sign_spend(tx, index, key, next_root or self.root(LIVE + 1), self.t)


def ok(n):
    return ["pass"] * n


def signed(w, tx, **kw):
    w.sign(tx, **kw)
    return tx


# ---------------------------------------------------------------- A1 - A12

def normal_cases(w):
    three = [w.deposit(2), w.deposit(3), w.deposit(4), w.deposit(LIVE)]
    return [
        rec("A1_rotation", signed(w, w.sweep()), ok(1), rule="accept"),
        rec("A2_payment", signed(w, w.sweep(payment=PAYMENT)), ok(1), rule="accept"),
        rec("A3_sweep_one_late_deposit", signed(w, w.sweep([w.deposit(4)])), ok(2), rule="accept"),
        rec("A4_sweep_three_deposits_one_generation",
            signed(w, w.sweep([w.deposit(4, n) for n in range(3)])), ok(4), rule="accept"),
        rec("A5_sweep_generations_2_3_4_and_live_address_with_payment",
            signed(w, w.sweep(three, payment=PAYMENT)), ok(5), rule="accept"),
    ]


def missing_live_cases(w):
    plain = m.transaction([m.foreign_input(("f1" * 32, 0), KAS), w.deposit(4)],
                          [m.output(2 * KAS - FEE, ORDINARY_SCRIPT)])
    deposit_first = m.transaction([w.deposit(4), w.deposit(3)], [w.successor(2 * KAS - FEE, covenant=None)])
    w.sign(deposit_first, g=4)  # the deposit's own (already used) key: key reuse attempt
    attacker = m.d_input(("e1" * 32, 0), KAS, w.attacker.root, w.foreign, "spend", covenant=w.foreign)
    hijack = m.transaction([attacker, w.deposit(4)],
                           [m.output(2 * KAS - FEE, w.t.script_hex(w.root(LIVE + 1), w.foreign), w.foreign, 0)])
    w.sign(hijack, key=w.attacker)
    moved = m.transaction([w.deposit(4), w.live()], [w.successor(LIVE_VALUE + DEPOSIT - FEE)])
    moved["outputs"][0]["authorizing_input"] = 1  # the continuation's authorizing input carries C
    w.sign(moved, index=1)
    return [
        rec("A6_sweep_without_live_input", plain, ["pass", "fail"], rule="W3"),
        rec("A6b_deposits_only_deposit_signs_with_its_old_key", deposit_first, ["fail", "fail"],
            rule="spend: lineage bound but input 0 carries no covenant; sweep: W1"),
        rec("A7_attacker_lineage_running_D_template_at_input_0", hijack, ["pass", "fail"], rule="W3"),
        rec("A8_live_vault_at_index_1", moved, ["fail", "fail"], rule="W1 (input 0), X1 (input 1)"),
    ]


def deposit_spend_cases(w):
    reuse = m.transaction([w.deposit(4)], [w.successor(DEPOSIT - FEE, covenant=None)])
    w.sign(reuse, g=4)
    garbage = copy(reuse)
    m.set_spend(garbage, 0, [bytes(8192), bytes(8192)], w.root(LIVE + 1))
    return [
        rec("A9_deposit_spent_with_its_old_key", reuse, ["fail"], rule="spend: bound lineage needs input 0 to carry it"),
        rec("A9b_deposit_spent_with_garbage_witness", garbage, ["fail"], rule="spend: lineage rules, then Lamport"),
    ]


def wrong_successor_cases(w):
    tampered = bytearray(w.t.redeem(w.root(LIVE + 1), w.C))
    tampered[-1] ^= 1
    variants = {
        "A10a_successor_other_root": w.script(LIVE - 1, w.C),
        "A10b_successor_foreign_lineage": w.script(LIVE + 1, w.foreign),
        "A10c_successor_zero_lineage": w.script(LIVE + 1, NONE),
        "A10d_successor_tampered_template": m.baseline.p2sh_script(bytes(tampered)).hex(),
        "A10e_successor_plain_address": ORDINARY_SCRIPT,
    }
    cases = []
    for name, script in variants.items():
        tx = w.sweep([w.deposit(4)])
        tx["outputs"][0]["script_hex"] = script
        cases.append(rec(name, signed(w, tx), ["fail", "pass"], rule="X6"))
    return cases


def continuation_count_cases(w):
    two = w.sweep([w.deposit(4)])
    two["outputs"][0]["value"] -= KAS
    two["outputs"].append(w.successor(KAS))
    none = w.sweep([w.deposit(4)])
    del none["outputs"][0]["covenant_id"], none["outputs"][0]["authorizing_input"]
    on_one = w.sweep([w.deposit(4)], payment=PAYMENT)
    del on_one["outputs"][0]["covenant_id"], on_one["outputs"][0]["authorizing_input"]
    on_one["outputs"][1].update(covenant_id=w.C, authorizing_input=0)
    return [
        rec("A11_two_outputs_carry_C", signed(w, two), ["fail", "pass"], rule="X3"),
        rec("A12_no_output_carries_C", signed(w, none), ["fail", "pass"], rule="X3"),
        rec("A13_C_continued_on_output_1", signed(w, on_one), ["fail", "pass"], rule="X3"),
    ]


# ---------------------------------------------------------------- A14 - A23

def merge_cases(w):
    second_c = w.deposit(4, covenant=w.C)
    attacker_vault = m.d_input(("e2" * 32, 0), KAS, w.attacker.root, w.foreign, covenant=w.foreign)
    spend_at_1 = w.sweep([copy(attacker_vault)])
    w.sign(spend_at_1)
    m.sign_spend(spend_at_1, 1, w.attacker, w.root(LIVE + 1), w.t)
    return [
        rec("A14_merge_second_C_input", signed(w, w.sweep([second_c])), ["fail", "pass"], rule="X2"),
        rec("A15_merge_foreign_lineage_via_sweep", signed(w, w.sweep([attacker_vault])), ["pass", "fail"], rule="W3"),
        rec("A15b_merge_foreign_lineage_via_spend_at_1", spend_at_1, ["pass", "fail"], rule="X1"),
    ]


def foreign_covenant_output_cases(w):
    genesis_on_payment = w.sweep([w.deposit(4)], payment=PAYMENT)
    pay = genesis_on_payment["outputs"][1]
    pay.update(covenant_id=m.covenant_id("c5" * 32, 0, [(1, pay)]), authorizing_input=0)
    forged = m.transaction([m.foreign_input(("f2" * 32, 0), 2 * KAS)], [w.successor(2 * KAS - FEE)])
    by_deposit = w.sweep([w.deposit(4)])
    by_deposit["outputs"][0]["authorizing_input"] = 1
    return [
        rec("A16_genesis_covenant_on_payment_output", signed(w, genesis_on_payment), ["fail", "pass"], rule="X5"),
        rec("A17_forged_C_output_by_genesis", forged, covenant=GENESIS_MISMATCH, rule="consensus genesis recompute"),
        rec("A18_C_output_authorized_by_non_C_input", signed(w, by_deposit), covenant=GENESIS_MISMATCH,
            rule="consensus genesis recompute"),
    ]


def after_signing(w, base, edit):
    tx = copy(base)
    edit(tx)
    return tx


def post_signing_cases(w):
    """Signed once, then changed: the digest no longer matches the witness."""
    paid = signed(w, w.sweep([w.deposit(4)], payment=PAYMENT))
    swept = signed(w, w.sweep([w.deposit(4), w.deposit(3)]))

    def setter(path, value):
        def edit(tx):
            target = tx
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
        return edit

    def move_deposit(tx):
        tx["inputs"][1]["constructor_args"][0] = m.hx(w.root(3))

    def add_deposit(tx):
        tx["inputs"].append(w.deposit(2, value=1_000))  # small: the fee cap still holds

    def remove_deposit(tx):
        tx["outputs"][0]["value"] -= tx["inputs"].pop()["utxo_value"]  # outputs stay within inputs

    def reorder(tx):
        tx["inputs"][1], tx["inputs"][2] = tx["inputs"][2], tx["inputs"][1]

    plans = [
        ("A19_payment_amount_altered", paid, setter(["outputs", 1, "value"], PAYMENT - 1), ["fail", "pass"]),
        ("A19b_payment_script_altered", paid, setter(["outputs", 1, "script_hex"], ORDINARY_SCRIPT), ["fail", "pass"]),
        ("A22a_swept_outpoint_altered", paid, setter(["inputs", 1, "prev_txid"], "d5" * 32), ["fail", "pass"]),
        ("A22b_swept_amount_altered", paid, setter(["inputs", 1, "utxo_value"], DEPOSIT + 1), ["fail", "pass"]),
        ("A22c_swept_script_altered", paid, move_deposit, ["fail", "pass"]),
        ("A22d_swept_covenant_id_altered", paid, setter(["inputs", 1, "covenant_id"], w.foreign), ["fail", "pass"]),
        ("A22e_swept_sequence_altered", paid, setter(["inputs", 1, "sequence"], 1), ["fail", "pass"]),
        ("A23a_swept_input_added", swept, add_deposit, ["fail", "pass", "pass", "pass"]),
        ("A23b_swept_input_removed", swept, remove_deposit, ["fail", "pass"]),
        ("A23c_swept_inputs_reordered", swept, reorder, ["fail", "pass", "pass"]),
    ]
    return [rec(name, after_signing(w, base, edit), inputs, rule="Lamport over the digest") for name, base, edit, inputs in plans]


def authorizing_input_cases(w):
    """X4 / genesis pinning: authorizing_input is not in the digest, so it is
    changed after signing; every changed value must be invalid."""
    base = signed(w, w.sweep([w.deposit(4)]))
    to_deposit = after_signing(w, base, lambda tx: tx["outputs"][0].update(authorizing_input=1))
    out_of_range = after_signing(w, base, lambda tx: tx["outputs"][0].update(authorizing_input=7))
    genesis = bootstrap_genesis(w, extra_input=True)
    genesis_moved = after_signing(w, genesis, lambda tx: tx["outputs"][0].update(authorizing_input=1))
    return [
        rec("A20_continuation_authorizing_input_0_to_1", to_deposit, covenant=GENESIS_MISMATCH,
            rule="consensus: a non-C input cannot continue C"),
        rec("A20b_continuation_authorizing_input_out_of_range", out_of_range, covenant=AUTH_OUT_OF_BOUNDS,
            rule="consensus bounds check"),
        rec("A21_genesis_with_two_inputs_valid", genesis, ok(2), rule="accept (S-A)"),
        rec("A21b_genesis_authorizing_input_0_to_1", genesis_moved, covenant=GENESIS_MISMATCH,
            rule="consensus genesis recompute"),
    ]


# ---------------------------------------------------------------- A24 - A36

def replay_cases(w):
    previous = m.transaction([m.d_input(("c4" * 32, 0), LIVE_VALUE, w.root(4), w.C, covenant=w.C)],
                             [w.successor(LIVE_VALUE - FEE, g=LIVE)])
    old_witness = w.sign(previous, g=4, next_root=w.root(LIVE))
    replayed = w.sweep()
    m.set_spend(replayed, 0, old_witness, w.root(LIVE))
    replayed["outputs"][0]["script_hex"] = w.script(LIVE, w.C)
    one = w.sweep([w.deposit(4)])
    witness = w.sign(one)
    other = w.sweep([w.deposit(4, n) for n in range(3)])
    m.set_spend(other, 0, witness, w.root(LIVE + 1))
    conflict_a = signed(w, w.sweep([w.deposit(4)]))
    conflict_b = signed(w, w.sweep([w.deposit(3)], payment=PAYMENT))
    return [
        rec("A24_previous_generation_witness_replayed", replayed, ["fail"], rule="Lamport root / nextRoot != root"),
        rec("A24b_previous_generation_tx_valid_in_its_time", previous, ok(1), rule="accept (gen 4 rotation)"),
        rec("A25_live_signature_reused_in_other_sweep", other, ["fail", "pass", "pass", "pass"], rule="Lamport over the digest"),
        rec("A27a_conflicting_sweep_1_script_valid", conflict_a, ok(2), rule="script-valid; one-time use is wallet-enforced"),
        rec("A27b_conflicting_sweep_2_script_valid", conflict_b, ok(2), rule="script-valid; one-time use is wallet-enforced"),
    ]


def fee_cases(w):
    six = [w.deposit(4, n) for n in range(6)]
    total = LIVE_VALUE + 6 * DEPOSIT
    over = w.sweep(six, fee=MAX_FEE + 1)
    at = w.sweep(six, fee=MAX_FEE)
    v5_rule_gap = w.sweep([w.deposit(4)], fee=DEPOSIT + MAX_FEE // 5)
    assert v5_rule_gap["outputs"][0]["value"] + MAX_FEE >= LIVE_VALUE  # v5's active-input-only cap would pass
    assert at["outputs"][0]["value"] + MAX_FEE == total
    return [
        rec("A29_fee_above_cap_across_inputs", signed(w, over), ["fail"] + ok(6), rule="fee cap over all inputs"),
        rec("A29b_fee_at_cap_across_inputs", signed(w, at), ok(7), rule="accept at the boundary"),
        rec("A29c_swept_value_burned_as_fee", signed(w, v5_rule_gap), ["fail", "pass"],
            rule="fee cap over all inputs (v5's active-input cap would accept)"),
    ]


def unbound_and_index_cases(w):
    a1 = m.d_input(("a1" * 32, 1), DEPOSIT, w.root(1), NONE)
    a0 = m.d_input(("a0" * 32, 1), DEPOSIT, w.root(0), NONE)
    alone = m.transaction([w.deposit(4)], [m.output(DEPOSIT - FEE, ORDINARY_SCRIPT)])
    foreign_cov = w.deposit(4, covenant=w.foreign)
    return [
        rec("A32_sweep_deposit_at_unbound_A1", signed(w, w.sweep([a1])), ["pass", "fail"], rule="W2"),
        rec("A32b_sweep_deposit_at_unbound_A0", signed(w, w.sweep([a0])), ["pass", "fail"], rule="W2"),
        rec("A33_sweep_at_index_0", alone, ["fail"], rule="W1"),
        rec("A34_deposit_carrying_foreign_covenant_swept", signed(w, w.sweep([foreign_cov])), ok(2),
            rule="accept: the foreign covenant ends"),
    ]


def malformed_cases(w):
    zero_out = after_signing(w, signed(w, w.sweep([w.deposit(4)])),
                             lambda tx: tx["outputs"][0].update(covenant_id=NONE.hex()))
    zero_live = w.sweep([w.deposit(4)])
    zero_live["inputs"][0]["covenant_id"] = NONE.hex()
    del zero_live["outputs"][0]["covenant_id"], zero_live["outputs"][0]["authorizing_input"]
    three = w.sweep([w.deposit(4)], payment=PAYMENT)
    three["outputs"][0]["value"] -= KAS
    three["outputs"].append(m.output(KAS, ORDINARY_SCRIPT))
    many = w.sweep([w.deposit(4, n) for n in range(16)], fee=MAX_FEE)
    full = w.sweep([w.deposit(4, n) for n in range(15)], fee=MAX_FEE)
    return [
        rec("A35a_zero_covenant_id_on_output_0", zero_out, covenant=GENESIS_MISMATCH, rule="consensus genesis recompute"),
        rec("A35b_live_utxo_with_zero_covenant_id", signed(w, zero_live), ["fail", "fail"],
            rule="spend: zero id is no covenant; sweep: W3"),
        rec("A36a_three_outputs", signed(w, three), ["fail", "pass"], rule="successor: at most 2 outputs"),
        rec("A36b_seventeen_inputs", signed(w, many), ["fail"] + ok(16), rule="MAX_INPUTS = 16"),
        rec("A36c_sixteen_inputs_script_limit", signed(w, full), ok(16), rule="accept by script (mass: see measurements)"),
    ]


# ---------------------------------------------------------------- bootstrap

def bootstrap_genesis(w, extra_input=False):
    """S-A: gen 0 (lineage 0, no covenant) -> output 0 = D(root1, 0) carrying a new genesis id."""
    inputs = [m.d_input(w.funding, 20 * KAS, w.root(0), NONE, "spend")]
    out = dict(w.genesis_out)
    if extra_input:
        inputs.append(m.foreign_input(("a2" * 32, 0), KAS))
        out = m.output(21 * KAS - FEE, w.script(1, NONE))
    cov = w.C if not extra_input else m.covenant_id(w.funding[0], 0, [(0, out)])
    tx = m.transaction(inputs, [dict(out, covenant_id=cov, authorizing_input=0)])
    w.sign(tx, g=0, next_root=w.root(1))
    return tx


def bootstrap_bind(w, lineage=None):
    """S-B: gen 1 (lineage 0, carries C) -> output 0 = D(root2, C) continuing C."""
    inputs = [m.d_input(("b1" * 32, 0), 20 * KAS - FEE, w.root(1), NONE, "spend", covenant=w.C)]
    out = m.output(20 * KAS - 2 * FEE, w.script(2, w.C if lineage is None else lineage), w.C, 0)
    tx = m.transaction(inputs, [out])
    w.sign(tx, g=1, next_root=w.root(2))
    return tx


def bootstrap_cases(w):
    first_live = m.transaction([m.d_input(("b2" * 32, 0), 20 * KAS - 2 * FEE, w.root(2), w.C, "spend", covenant=w.C)],
                               [m.output(20 * KAS - 3 * FEE, w.script(3, w.C), w.C, 0)])
    w.sign(first_live, g=2, next_root=w.root(3))
    plain = m.transaction([m.d_input(w.funding, 20 * KAS, w.root(0), NONE, "spend")],
                          [m.output(20 * KAS - FEE, w.script(1, NONE))])
    w.sign(plain, g=0, next_root=w.root(1))
    claims_c = m.transaction([m.d_input(w.funding, 20 * KAS, w.root(0), NONE, "spend")],
                             [m.output(20 * KAS - FEE, w.script(1, NONE), w.C, 0)])
    claims_c["outputs"][0]["value"] -= 1  # a different output than the genesis id commits to
    w.sign(claims_c, g=0, next_root=w.root(1))
    adopt = m.transaction([m.d_input(w.funding, 20 * KAS, w.root(0), NONE, "spend"),
                           m.foreign_input(("e3" * 32, 0), KAS, covenant=w.foreign)],
                          [m.output(21 * KAS - FEE, w.script(1, NONE), w.foreign, 1)])
    w.sign(adopt, g=0, next_root=w.root(1))
    rebind = copy(first_live)  # a bound generation tries to move to another lineage
    rebind["outputs"][0]["script_hex"] = w.script(3, w.foreign)
    w.sign(rebind, g=2, next_root=w.root(3))
    sweep_into_genesis = bootstrap_genesis(w)
    sweep_into_genesis["inputs"].append(w.deposit(4))
    sweep_into_genesis["outputs"][0]["value"] += DEPOSIT
    sweep_into_genesis["outputs"][0]["covenant_id"] = m.covenant_id(
        w.funding[0], 0, [(0, {k: sweep_into_genesis["outputs"][0][k] for k in ("value", "script_hex")})])
    w.sign(sweep_into_genesis, g=0, next_root=w.root(1))
    return [
        rec("B1_bootstrap_genesis_S-A", bootstrap_genesis(w), ok(1), rule="accept", group="bootstrap"),
        rec("B2_bootstrap_bind_S-B", bootstrap_bind(w), ok(1), rule="accept", group="bootstrap"),
        rec("B3_first_live_rotation_S-C", first_live, ok(1), rule="accept", group="bootstrap"),
        rec("A30a_bind_with_foreign_lineage", bootstrap_bind(w, w.foreign), ["fail"], rule="X6", group="bootstrap"),
        rec("A30b_bind_with_zero_lineage", bootstrap_bind(w, NONE), ["fail"], rule="X6", group="bootstrap"),
        rec("A30c_bound_generation_cannot_change_lineage", rebind, ["fail"], rule="X6", group="bootstrap"),
        rec("A31a_genesis_without_covenant", plain, ["fail"], rule="S-A requires a genesis on output 0", group="bootstrap"),
        rec("A31b_genesis_claiming_wrong_id", claims_c, covenant=GENESIS_MISMATCH, rule="consensus genesis recompute",
            group="bootstrap"),
        rec("A31c_genesis_adopting_foreign_continuation", adopt, ["fail", "pass"], rule="S-A: output 0 id must be new",
            group="bootstrap"),
        rec("A31d_sweep_into_unbound_genesis", sweep_into_genesis, ["pass", "fail"],
            rule="W3 (no lineage before binding)", group="bootstrap"),
    ]


# ------------------------------------------- late deposits at used addresses

def unbound_reuse(w, g, covenant=None):
    """A late deposit at unbound A0/A1 spent by that generation's (already
    used) key: S-A without a covenant, S-B with one. Accepted: the hazard the
    wallet must refuse (one-time key reuse), not something the contract stops."""
    deposit = m.d_input((f"{0xa5 + g:02x}" * 32, 3), DEPOSIT, w.root(g), NONE, "spend", covenant=covenant)
    out = m.output(DEPOSIT - FEE, w.script(g + 1, covenant or NONE))
    cov = covenant or m.covenant_id(deposit["prev_txid"], 3, [(0, out)])
    tx = m.transaction([deposit], [dict(out, covenant_id=cov, authorizing_input=0)])
    w.sign(tx, g=g, next_root=w.root(g + 1))
    return tx


def late_deposit_cases(w):
    """An old key's only remaining reach is a late deposit at its own address."""
    foreign = w.deposit(4, covenant=w.foreign)
    foreign["d_entry"] = "spend"
    keep_foreign = m.transaction([foreign], [m.output(DEPOSIT - FEE, w.script(LIVE + 1, w.C), w.foreign, 0)])
    w.sign(keep_foreign, g=4)
    plain = w.deposit(4)
    plain["d_entry"] = "spend"
    out = m.output(DEPOSIT - FEE, w.script(LIVE + 1, w.C))
    new_genesis = m.transaction([plain], [dict(out, covenant_id=m.covenant_id(plain["prev_txid"], 0, [(0, out)]),
                                               authorizing_input=0)])
    w.sign(new_genesis, g=4)
    forged = unbound_reuse(w, 0)
    m.set_spend(forged, 0, [bytes(8192), bytes(8192)], w.root(1))
    return [
        rec("L1_old_key_spends_foreign_covenant_deposit_at_bound_address", keep_foreign, ["fail"],
            rule="spend: input covenant must equal the bound lineage", group="late"),
        rec("L2_old_key_restarts_genesis_from_bound_address", new_genesis, ["fail"],
            rule="spend: S-A needs lineage 0", group="late"),
        rec("L3_HAZARD_A0_late_deposit_spent_by_reused_key_0", unbound_reuse(w, 0), ok(1),
            rule="accept: unbound A0 is S-A forever; wallet must refuse key reuse", group="late"),
        rec("L4_HAZARD_A1_late_deposit_spent_by_reused_key_1", unbound_reuse(w, 1), ok(1),
            rule="accept: unbound A1 is S-A forever; wallet must refuse key reuse", group="late"),
        rec("L5_HAZARD_A1_foreign_covenant_deposit_bound_by_reused_key_1", unbound_reuse(w, 1, w.foreign), ok(1),
            rule="accept: S-B binds whatever covenant the input carries", group="late"),
        rec("L6_A0_late_deposit_without_key_0", forged, ["fail"], rule="Lamport", group="late"),
    ]


def inbox_cases(w):
    """The reusable deposit address: the live vault, and only it, sweeps it."""
    two = w.sweep([w.inbox_deposit(0), w.inbox_deposit(1)])
    mixed = w.sweep([w.inbox_deposit(0), w.deposit(4)], payment=PAYMENT)
    funder = m.foreign_input(("f0" * 32, 0), DEPOSIT)
    no_vault = m.transaction([funder, w.inbox_deposit()], [m.output(2 * DEPOSIT - FEE, ORDINARY_SCRIPT)])
    zero = m.transaction([copy(funder), w.inbox_deposit(lineage=NONE)], [m.output(2 * DEPOSIT - FEE, ORDINARY_SCRIPT)])
    attacker_vault = m.d_input(("e2" * 32, 0), KAS, w.attacker.root, w.foreign, "spend", covenant=w.foreign)
    attacker = m.transaction([attacker_vault, w.inbox_deposit()],
                             [m.output(KAS + DEPOSIT - FEE, w.t.script_hex(w.root(LIVE + 1), w.foreign), w.foreign, 0)])
    w.sign(attacker, key=w.attacker)
    old_key = w.deposit(4)
    old = m.transaction([old_key, w.inbox_deposit()], [m.output(2 * DEPOSIT - FEE, w.script(LIVE + 1, w.C))])
    w.sign(old, g=4)
    at0 = m.transaction([w.inbox_deposit(), w.live()], [w.successor(LIVE_VALUE + DEPOSIT - FEE)])
    at0["outputs"][0]["authorizing_input"] = 1
    w.sign(at0, index=1)
    stale = w.sweep()
    w.sign(stale)
    stale["inputs"].append(w.inbox_deposit())
    stale["outputs"][0]["value"] += DEPOSIT
    burned = w.sweep([w.inbox_deposit()], fee=DEPOSIT + FEE)
    return [
        rec("I1_inbox_deposit_swept_by_live_vault", signed(w, w.sweep([w.inbox_deposit()])), ok(2), group="inbox"),
        rec("I2_two_deposits_at_one_inbox_address", signed(w, two), ok(3), group="inbox"),
        rec("I3_inbox_and_old_address_deposits_with_payment", signed(w, mixed), ok(3), group="inbox"),
        rec("I4_inbox_without_live_vault", no_vault, ["pass", "fail"], rule="inbox: input 0 carries C", group="inbox"),
        rec("I5_inbox_next_to_foreign_lineage_vault", attacker, ["pass", "fail"],
            rule="inbox: input 0 carries C", group="inbox"),
        rec("I6_old_bound_key_at_input_0_claims_inbox", old, ["fail", "fail"],
            rule="spend: bound lineage needs its covenant; inbox: input 0 carries C", group="inbox"),
        rec("I7_inbox_at_index_0", at0, ["fail", "fail"], rule="inbox: index != 0; spend: X1", group="inbox"),
        rec("I8_inbox_added_after_signing", stale, ["fail", "pass"], rule="Lamport", group="inbox"),
        rec("I9_inbox_value_burned_as_fee", signed(w, burned), ["fail", "pass"], rule="fee cap over all inputs",
            group="inbox"),
        rec("I10_inbox_with_zero_lineage", zero, ["pass", "fail"], rule="inbox: lineage id nonzero", group="inbox"),
    ]


# ------------------------------------------- v5 suites re-run against Design D

def base(w):
    """v5's base shape: vault + one other input, successor + payment; the
    other input is a late deposit at generation 4."""
    return w.sweep([w.deposit(4)], payment=PAYMENT)


def witness_cases(w):
    tx = base(w)
    witness = w.sign(tx)
    digest = m.digest(tx, w.t, 0)
    assert w.keys[LIVE].verify(digest, witness)
    flip = m.baseline.flip_byte

    def with_witness(wit, root=None):
        bad = copy(tx)
        m.set_spend(bad, 0, wit, w.root(LIVE + 1))
        if root:
            bad["inputs"][0]["constructor_args"][0] = m.hx(root)
        return bad

    other = w.keys[LIVE].sign(flip(digest, 31))
    cases = [
        ("valid_tx_bound_signature", with_witness(witness), ok(2)),
        ("reject_altered_lamport_secret", with_witness([flip(witness[0], 0), witness[1]]), ["fail", "pass"]),
        ("reject_altered_opposite_hash", with_witness([witness[0], flip(witness[1], 8191)]), ["fail", "pass"]),
        ("reject_signature_over_other_digest", with_witness(other), ["fail", "pass"]),
    ]
    cases.append(("reject_altered_merkle_root", with_witness(witness, flip(w.root(LIVE), 0)), ["fail", "pass"]))
    return [rec(n, t, i, rule="Lamport", group="witness") for n, t, i in cases]


def binding_mutations(w):
    """v5's 13 transaction-binding mutations on the D base transaction."""
    def setter(path, value):
        def edit(tx):
            target = tx
            for key in path[:-1]:
                target = target[key]
            target[path[-1]] = value
        return edit

    def add_input(tx):
        tx["inputs"].append(m.foreign_input(("55" * 32, 1), 1_000))

    def drop_payment(tx):
        tx["outputs"][0]["value"] += tx["outputs"].pop()["value"]

    def move_vault(tx):
        tx["inputs"].reverse()
        tx["outputs"][0]["authorizing_input"] = 1

    def other_generation(tx):
        tx["inputs"][1]["constructor_args"][0] = m.hx(w.root(3))

    return {
        "input_outpoint_txid": (setter(["inputs", 1, "prev_txid"], "23" * 32), None),
        "input_outpoint_index": (setter(["inputs", 0, "prev_index"], 1), None),
        "input_sequence": (setter(["inputs", 1, "sequence"], 1), None),
        "input_amount": (setter(["inputs", 1, "utxo_value"], DEPOSIT + 1), None),
        "input_locking_script": (other_generation, None),
        "input_covenant_id": (setter(["inputs", 1, "covenant_id"], "67" * 32), None),
        "output_value": (setter(["outputs", 0, "value"], base(w)["outputs"][0]["value"] - 1), None),
        "output_locking_script": (setter(["outputs", 1, "script_hex"], "aa20" + "45" * 32 + "87"), None),
        "tx_version": (setter(["version"], 0), None),
        "locktime": (setter(["lock_time"], 1), None),
        "input_count": (add_input, ok(3)),
        "output_count": (drop_payment, None),
        # D adaptation: the lineage is pinned to input 0 (X1), so the re-signed
        # control fails too (input 0 by W1, input 1 by X1).
        "active_input_index": (move_vault, ["fail", "fail"]),
    }


def binding_cases(w):
    cases = []
    witness = w.sign(base(w))
    for name, (edit, control) in binding_mutations(w).items():
        mutated = base(w)
        edit(mutated)
        signer = 1 if name == "active_input_index" else 0
        stale = copy(mutated)
        m.set_spend(stale, signer, witness, w.root(LIVE + 1))
        n = len(mutated["inputs"])
        stale_expect = ["pass"] * n
        stale_expect[signer] = "fail"
        if name == "active_input_index":
            stale_expect = ["fail", "fail"]
        cases.append(rec(f"reject_mutated_{name}", stale, stale_expect, rule="Lamport over the digest", group="binding"))
        w.sign(mutated, index=signer)
        cases.append(rec(f"control_resigned_{name}", mutated, control or ok(n),
                         rule="X1" if control and "fail" in control else "accept", group="binding"))
    return cases


def successor_cases(w):
    """v5's successor scenarios, adapted: the successor must carry C."""
    tampered = bytearray(w.t.redeem(w.root(LIVE + 1), w.C))
    tampered[-1] ^= 1
    out0 = base(w)["outputs"][0]["value"]

    def set0(**fields):
        return lambda tx: tx["outputs"][0].update(fields)

    def extra_output(tx):
        tx["outputs"][0]["value"] = 4 * KAS
        tx["outputs"].append(m.output(out0 - 4 * KAS, ORDINARY_SCRIPT))

    def drop_payment(tx):
        tx["outputs"][0]["value"] += tx["outputs"].pop()["value"]

    total = LIVE_VALUE + DEPOSIT
    plans = [
        ("valid_successor_next_root", None, lambda tx: None, "pass", "accept"),
        ("valid_successor_only_no_payment", None, drop_payment, "pass", "accept"),
        ("reject_ordinary_output_replaces_successor", None, set0(script_hex=ORDINARY_SCRIPT), "fail", "X6"),
        ("reject_successor_root_differs_from_argument", w.root(LIVE - 1), lambda tx: None, "fail", "X6"),
        ("reject_successor_with_other_root", None, set0(script_hex=w.script(LIVE - 1, w.C)), "fail", "X6"),
        ("reject_successor_reusing_current_root", w.root(LIVE), set0(script_hex=w.script(LIVE, w.C)), "fail",
         "nextRoot != root"),
        ("reject_successor_wrong_locking_script", None,
         set0(script_hex=m.baseline.p2sh_script(bytes(tampered)).hex()), "fail", "X6"),
        ("reject_successor_moved_to_output_1", None, lambda tx: tx["outputs"].reverse(), "fail", "X3"),
        ("reject_balance_leaked_to_fee", None, set0(value=total - PAYMENT - MAX_FEE - 1), "fail", "fee cap"),
        ("accept_fee_at_max_fee", None, set0(value=total - PAYMENT - MAX_FEE), "pass", "accept"),
        ("reject_balance_split_to_extra_output", None, extra_output, "fail", "at most 2 outputs"),
        ("reject_successor_without_covenant", None,
         lambda tx: (tx["outputs"][0].pop("covenant_id"), tx["outputs"][0].pop("authorizing_input")), "fail", "X3"),
        ("reject_covenant_on_payment_output", None,
         lambda tx: tx["outputs"][1].update(covenant_id="66" * 32, authorizing_input=1), "fail", "X5"),
    ]
    cases = []
    for name, next_root, edit, expect, rule in plans:
        tx = base(w)
        edit(tx)
        if name == "reject_covenant_on_payment_output":
            tx["inputs"][1]["covenant_id"] = "66" * 32  # a continuable foreign covenant, as in v5
        w.sign(tx, next_root=next_root)
        cases.append(rec(name, tx, [expect, "pass"], rule=rule, group="successor"))
    return cases


# --------------------------------------------------------- bits and measures

def bit_coverage_cases(w):
    """For every digest bit i: a genuine live-key signature over the digest
    with bit i flipped, submitted with the original transaction."""
    tx = base(w)
    digest = m.digest(tx, w.t, 0)
    cases = []
    for i in range(256):
        flipped = bytearray(digest)
        flipped[i // 8] ^= 0x80 >> (i % 8)
        witness = w.keys[LIVE].sign(bytes(flipped))
        forged = w.keys[LIVE].verify(digest, witness)
        bad = copy(tx)
        m.set_spend(bad, 0, witness, w.root(LIVE + 1))
        name = f"{'accept_forged' if forged else 'reject'}_digest_bit_{i:03d}_flipped"
        cases.append(rec(name, bad, ["pass" if forged else "fail", "pass"], rule="Lamport bit i", group="bits"))
    return cases


MEASURED = ["M_bootstrap_genesis_S-A", "M_bootstrap_bind_S-B", "M_rotation", "M_payment"]


def measurement_cases(w, max_deposits=15):
    cases = [
        rec("M_bootstrap_genesis_S-A", bootstrap_genesis(w), ok(1), group="measure"),
        rec("M_bootstrap_bind_S-B", bootstrap_bind(w), ok(1), group="measure"),
        rec("M_rotation", signed(w, w.sweep()), ok(1), group="measure"),
        rec("M_payment", signed(w, w.sweep(payment=PAYMENT)), ok(1), group="measure"),
    ]
    for n in range(1, max_deposits + 1):
        tx = w.sweep([w.deposit(4, k) for k in range(n)], fee=MAX_FEE)
        cases.append(rec(f"M_sweep_{n:02d}_deposits", signed(w, tx), ok(n + 1), group="measure"))
    for n in (1, 7, max_deposits):
        tx = w.sweep([w.inbox_deposit(k) for k in range(n)], fee=MAX_FEE)
        cases.append(rec(f"M_inbox_sweep_{n:02d}_deposits", signed(w, tx), ok(n + 1), group="measure"))
    return cases


def all_cases(w):
    groups = [normal_cases, missing_live_cases, deposit_spend_cases, wrong_successor_cases, continuation_count_cases,
              merge_cases, foreign_covenant_output_cases, post_signing_cases, authorizing_input_cases, replay_cases,
              fee_cases, unbound_and_index_cases, malformed_cases, bootstrap_cases, late_deposit_cases, inbox_cases,
              witness_cases,
              binding_cases, successor_cases, measurement_cases]
    return [case for group in groups for case in group(w)]
