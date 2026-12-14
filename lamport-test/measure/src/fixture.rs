//! Debugger test case (JSON) -> Kaspa transaction and UTXO entries.
//!
//! The vault's redeem script is instantiated from the case's constructor
//! argument through the official SilverScript ABI (template prefix, encoded
//! runtime state, template suffix), so every generation's script is built the
//! same way `validateOutputState` and the compiler build it.

use std::collections::BTreeMap;

use kaspa_consensus_core::Hash;
use kaspa_consensus_core::mass::ComputeBudget;
use kaspa_consensus_core::subnets::SUBNETWORK_ID_NATIVE;
use kaspa_consensus_core::tx::{
    CovenantBinding, ScriptPublicKey, Transaction, TransactionId, TransactionInput, TransactionOutpoint, TransactionOutput, UtxoEntry,
};
use kaspa_txscript::script_builder::ScriptBuilder;
use kaspa_txscript::{EngineFlags, pay_to_script_hash_script};
use serde_json::Value;
use silverscript_abi::{ArtifactValue, SilAbiArtifact, SilContractArtifact, encode_contract_entry_sig_script, encode_runtime_state_script};
use silverscript_debugger_session::args::{parse_artifact_args, parse_hex_bytes};

use crate::Res;

pub const ENTRY: &str = "spend";
const STATE_FIELD: &str = "root";

pub struct Fixture {
    pub tx: Transaction,
    pub utxos: Vec<UtxoEntry>,
    pub active: usize,
    pub redeem: Vec<u8>,
}

/// The artifact's single compiled contract (every vault variant compiles one).
pub fn contract_of(artifact: &SilAbiArtifact) -> Res<(&String, &SilContractArtifact)> {
    let mut contracts = artifact.contracts.iter();
    let only = contracts.next().ok_or("artifact has no contract")?;
    if contracts.next().is_some() {
        return Err("artifact has more than one contract".into());
    }
    Ok(only)
}

/// Redeem script for the vault whose state root is `root`.
pub fn instantiate(artifact: &SilAbiArtifact, contract: &SilContractArtifact, root: Vec<u8>) -> Res<Vec<u8>> {
    instantiate_state(artifact, contract, &BTreeMap::from([(STATE_FIELD.to_string(), ArtifactValue::Bytes(root))]))
}

/// Redeem script for the contract with the given runtime state fields.
pub fn instantiate_state(
    artifact: &SilAbiArtifact,
    contract: &SilContractArtifact,
    state: &BTreeMap<String, ArtifactValue>,
) -> Res<Vec<u8>> {
    let compiled = &contract.compiled;
    let (prefix, _, suffix) = compiled.script_parts(&compiled.bytecode).ok_or("state span outside the bytecode")?;
    let encoded = encode_runtime_state_script(artifact, &contract.runtime_state, state)?;
    Ok([prefix, encoded.as_slice(), suffix].concat())
}

pub fn strings(case: &Value, key: &str) -> Res<Vec<String>> {
    let list = case[key].as_array().ok_or_else(|| format!("case has no {key}"))?;
    Ok(list.iter().map(|a| a.as_str().unwrap_or_default().to_string()).collect())
}

pub fn hash32(raw: &Value) -> Res<Option<Hash>> {
    match raw.as_str() {
        None => Ok(None),
        Some(hex) => Ok(Some(Hash::from_bytes(parse_hex_bytes(hex)?.try_into().map_err(|_| "expected 32 bytes")?))),
    }
}

pub fn u64_of(v: &Value, key: &str) -> u64 {
    v[key].as_u64().unwrap_or(0)
}

fn signature_script(artifact: &SilAbiArtifact, args: &[String], redeem: &[u8]) -> Res<Vec<u8>> {
    entry_signature_script(artifact, ENTRY, args, redeem)
}

/// Signature script calling `entry_name` with `args`, followed by the redeem script push.
pub fn entry_signature_script(artifact: &SilAbiArtifact, entry_name: &str, args: &[String], redeem: &[u8]) -> Res<Vec<u8>> {
    let (name, contract) = contract_of(artifact)?;
    let entry = contract.entry(entry_name).ok_or("entry missing")?;
    let typed = parse_artifact_args(artifact, contract, &entry.params, args)?;
    let action = encode_contract_entry_sig_script(artifact, name, entry_name, &typed)?;
    let mut builder = ScriptBuilder::with_flags(EngineFlags::default());
    builder.add_ops(&action)?;
    builder.add_data(redeem)?;
    Ok(builder.drain())
}

pub fn build_input(raw: &Value, sig_script: Vec<u8>, budget: ComputeBudget) -> Res<TransactionInput> {
    let txid = TransactionId::from_bytes(parse_hex_bytes(raw["prev_txid"].as_str().ok_or("prev_txid")?)?.try_into().map_err(|_| "txid")?);
    let outpoint = TransactionOutpoint::new(txid, u64_of(raw, "prev_index") as u32);
    Ok(TransactionInput::new_with_compute_budget(outpoint, sig_script, u64_of(raw, "sequence"), budget.value()))
}

pub fn build_utxo(raw: &Value, vault_spk: &ScriptPublicKey) -> Res<UtxoEntry> {
    let spk = match raw["utxo_script_hex"].as_str() {
        Some(hex) => ScriptPublicKey::new(0, parse_hex_bytes(hex)?.into()),
        None => vault_spk.clone(),
    };
    Ok(UtxoEntry::new(u64_of(raw, "utxo_value"), spk, 0, false, hash32(&raw["covenant_id"])?))
}

pub fn build_output(raw: &Value) -> Res<TransactionOutput> {
    let spk = ScriptPublicKey::new(0, parse_hex_bytes(raw["script_hex"].as_str().ok_or("script_hex")?)?.into());
    let covenant = hash32(&raw["covenant_id"])?
        .map(|id| CovenantBinding::new(raw["authorizing_input"].as_u64().unwrap_or(0) as u16, id));
    Ok(TransactionOutput { value: u64_of(raw, "value"), script_public_key: spk, covenant })
}

/// The case's transaction; the active input carries the vault witness and `budget`.
pub fn build_fixture(artifact: &SilAbiArtifact, case: &Value, budget: ComputeBudget) -> Res<Fixture> {
    let tx = &case["tx"];
    let active = u64_of(tx, "active_input_index") as usize;
    let root = parse_hex_bytes(strings(case, "constructor_args")?.first().ok_or("no constructor argument")?)?;
    let redeem = instantiate(artifact, contract_of(artifact)?.1, root)?;
    let vault_spk = pay_to_script_hash_script(&redeem);
    let sig = signature_script(artifact, &strings(case, "args")?, &redeem)?;

    let mut inputs = Vec::new();
    let mut utxos = Vec::new();
    for (i, raw) in tx["inputs"].as_array().ok_or("inputs")?.iter().enumerate() {
        let (script, input_budget) = if i == active { (sig.clone(), budget) } else { (vec![], ComputeBudget(0)) };
        inputs.push(build_input(raw, script, input_budget)?);
        utxos.push(build_utxo(raw, &vault_spk)?);
    }
    let outputs = tx["outputs"].as_array().ok_or("outputs")?.iter().map(build_output).collect::<Res<Vec<_>>>()?;
    let version = u64_of(tx, "version") as u16;
    let tx = Transaction::new(version, inputs, outputs, u64_of(tx, "lock_time"), SUBNETWORK_ID_NATIVE, 0, vec![]);
    Ok(Fixture { tx, utxos, active, redeem })
}
