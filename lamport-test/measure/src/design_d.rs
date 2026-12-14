//! Design D (experimental) transaction construction, shared by `dvault`
//! (local whole-transaction checks) and the testnet harness. A record is the
//! oracle's JSON form: D inputs carry `constructor_args` [root, lineage],
//! `d_entry` and `d_args`; foreign inputs carry `utxo_script_hex` and an
//! optional `signature_script_hex`.

use std::collections::BTreeMap;

use kaspa_consensus_core::mass::{ComputeBudget, ScriptUnits};
use kaspa_consensus_core::subnets::SUBNETWORK_ID_NATIVE;
use kaspa_consensus_core::tx::{ScriptPublicKey, Transaction};
use kaspa_txscript::pay_to_script_hash_script;
use serde_json::Value;
use silverscript_abi::{ArtifactValue, SilAbiArtifact};
use silverscript_debugger_session::args::parse_hex_bytes;

use crate::Res;
use crate::execution::execute_input;
use crate::fixture::{Fixture, build_input, build_output, build_utxo, contract_of, entry_signature_script, instantiate_state, strings, u64_of};

const STATE_FIELDS: [&str; 2] = ["root", "lineage"];

pub fn hex_bytes(raw: &Value, what: &str) -> Res<Vec<u8>> {
    Ok(parse_hex_bytes(raw.as_str().ok_or_else(|| format!("missing {what}"))?)?)
}

/// A Design D input's redeem script from its constructor arguments [root, lineage]
/// (the contract state), or None for a foreign input.
pub fn d_redeem(artifact: &SilAbiArtifact, raw: &Value) -> Res<Option<Vec<u8>>> {
    let Some(state) = raw.get("constructor_args") else { return Ok(None) };
    let values = state.as_array().filter(|v| v.len() == STATE_FIELDS.len()).ok_or("constructor_args must be [root, lineage]")?;
    let fields = STATE_FIELDS.iter().zip(values).map(|(k, v)| Ok((k.to_string(), ArtifactValue::Bytes(hex_bytes(v, k)?))));
    let map = fields.collect::<Res<BTreeMap<_, _>>>()?;
    Ok(Some(instantiate_state(artifact, contract_of(artifact)?.1, &map)?))
}

pub fn signature_script(artifact: &SilAbiArtifact, raw: &Value, redeem: &Option<Vec<u8>>) -> Res<Vec<u8>> {
    match redeem {
        Some(redeem) => {
            let entry = raw["d_entry"].as_str().ok_or("D input without d_entry")?;
            entry_signature_script(artifact, entry, &strings(raw, "d_args")?, redeem)
        }
        None => Ok(raw["signature_script_hex"].as_str().map(parse_hex_bytes).transpose()?.unwrap_or_default()),
    }
}

/// The whole transaction; each input carries its own witness and `budgets[i]`.
pub fn build(artifact: &SilAbiArtifact, record: &Value, budgets: &[ComputeBudget]) -> Res<Fixture> {
    let tx = &record["tx"];
    let mut inputs = Vec::new();
    let mut utxos = Vec::new();
    let mut first_redeem = Vec::new();
    for (i, raw) in tx["inputs"].as_array().ok_or("inputs")?.iter().enumerate() {
        let redeem = d_redeem(artifact, raw)?;
        let spk = redeem.as_deref().map(pay_to_script_hash_script).unwrap_or_else(|| ScriptPublicKey::new(0, vec![].into()));
        let sig = signature_script(artifact, raw, &redeem)?;
        inputs.push(build_input(raw, sig, budgets.get(i).copied().unwrap_or(ComputeBudget(0)))?);
        utxos.push(build_utxo(raw, &spk)?);
        if i == 0 {
            first_redeem = redeem.unwrap_or_default();
        }
    }
    let outputs = tx["outputs"].as_array().ok_or("outputs")?.iter().map(build_output).collect::<Res<Vec<_>>>()?;
    let version = u64_of(tx, "version") as u16;
    let tx = Transaction::new(version, inputs, outputs, u64_of(tx, "lock_time"), SUBNETWORK_ID_NATIVE, 0, vec![]);
    Ok(Fixture { tx, utxos, active: 0, redeem: first_redeem })
}

/// Per-input outcome: Ok(script units) or Err(reason).
pub fn run_inputs(fixture: &Fixture, limits: Option<&[ScriptUnits]>) -> Vec<Result<ScriptUnits, String>> {
    (0..fixture.tx.inputs.len())
        .map(|i| execute_input(fixture, i, limits.map_or(ScriptUnits(u64::MAX), |l| l[i])))
        .collect()
}

/// Commits each passing input's covering budget and re-validates every input
/// under exactly the limit consensus applies.
pub fn committed(artifact: &SilAbiArtifact, record: &Value) -> Res<(Fixture, Vec<Result<ScriptUnits, String>>)> {
    committed_with(artifact, record, ScriptUnits(0))
}

/// As `committed`, but an input that fails without a limit commits a budget
/// covering `failing_units`, so a node runs it up to the rule that rejects it
/// instead of stopping at the budget (adversarial network tests).
pub fn committed_with(
    artifact: &SilAbiArtifact,
    record: &Value,
    failing_units: ScriptUnits,
) -> Res<(Fixture, Vec<Result<ScriptUnits, String>>)> {
    let probe = build(artifact, record, &[])?;
    let budgets = run_inputs(&probe, None)
        .iter()
        .map(|r| ComputeBudget::checked_covering_script_units(*r.as_ref().unwrap_or(&failing_units)).ok_or("budget overflow"))
        .collect::<Result<Vec<_>, _>>()?;
    let fixture = build(artifact, record, &budgets)?;
    let limits: Vec<ScriptUnits> = fixture.tx.inputs.iter().map(|i| i.compute_commit.allowed_script_units()).collect();
    let results = run_inputs(&fixture, Some(&limits));
    Ok((fixture, results))
}

pub fn verdict(result: &Result<ScriptUnits, String>) -> String {
    match result {
        Ok(_) => "pass".into(),
        Err(reason) if reason.starts_with("covenant rules:") => reason.clone(),
        Err(_) => "fail".into(),
    }
}
