//! Design D (experimental) whole-transaction checker. Analysis only.
//!
//!   dvault covid                                   stdin {"txid","index","outputs":[{"index","value","script_hex"}]}
//!                                                  -> official covenant_id() (consensus/core hashing/covenant_id.rs)
//!   dvault check   <artifact.json> <transactions.json>
//!   dvault measure <artifact.json> <transactions.json> <name>...
//!
//! `check` builds every transaction of the Design D oracle with the official
//! kaspa-consensus-core types, runs CovenantsContext::from_tx (the covenant
//! rules consensus applies before scripts) and then EVERY input's script with
//! the official TxScriptEngine under its committed compute budget, and compares
//! each result with the oracle's expectation. The debugger, by contrast, runs
//! only the active input and cannot represent a from_tx rejection.
//! This is script and covenant validation, not full consensus validation
//! (no UTXO set, signature-script mass or block context).

use std::io::Read;

use kaspa_consensus_core::hashing::covenant_id::covenant_id;
use kaspa_consensus_core::mass::ScriptUnits;
use kaspa_consensus_core::tx::{ScriptPublicKey, TransactionId, TransactionOutpoint, TransactionOutput};
use lamport_vault_measure::Res;
use lamport_vault_measure::design_d::{committed, hex_bytes, verdict};
use lamport_vault_measure::fixture::u64_of;
use lamport_vault_measure::mass_report::MassReport;
use serde_json::Value;
use silverscript_abi::SilAbiArtifact;

fn covid_command() -> Res<()> {
    let mut text = String::new();
    std::io::stdin().read_to_string(&mut text)?;
    let req: Value = serde_json::from_str(&text)?;
    let txid = TransactionId::from_bytes(hex_bytes(&req["txid"], "txid")?.try_into().map_err(|_| "txid")?);
    let outputs = req["outputs"].as_array().ok_or("outputs")?;
    let built = outputs
        .iter()
        .map(|o| {
            let spk = ScriptPublicKey::new(0, hex_bytes(&o["script_hex"], "script_hex")?.into());
            Ok((u64_of(o, "index") as u32, TransactionOutput { value: u64_of(o, "value"), script_public_key: spk, covenant: None }))
        })
        .collect::<Res<Vec<_>>>()?;
    let id = covenant_id(TransactionOutpoint::new(txid, u64_of(&req, "index") as u32), built.iter().map(|(i, o)| (*i, o)));
    println!("{id}");
    Ok(())
}

/// "ok" when every expectation holds, else a description of the mismatch.
fn compare(record: &Value, results: &[Result<ScriptUnits, String>]) -> String {
    let expect = &record["expect"];
    if let Some(rule) = expect["covenant_rules"].as_str().filter(|r| *r != "ok") {
        return match &results[0] {
            Err(reason) if reason.starts_with("covenant rules:") && reason.contains(rule) => "ok".into(),
            other => format!("expected covenant rejection {rule}, got {}", verdict(other)),
        };
    }
    let wanted: Vec<&str> = expect["inputs"].as_array().map(|a| a.iter().filter_map(Value::as_str).collect()).unwrap_or_default();
    let got: Vec<String> = results.iter().map(verdict).collect();
    if wanted.len() == got.len() && wanted.iter().zip(&got).all(|(w, g)| w == g) {
        "ok".into()
    } else {
        format!("expected inputs {wanted:?}, got {got:?}")
    }
}

fn load(artifact_path: &str, transactions_path: &str) -> Res<(SilAbiArtifact, Vec<Value>)> {
    let artifact: SilAbiArtifact = serde_json::from_str(&std::fs::read_to_string(artifact_path)?)?;
    let file: Value = serde_json::from_str(&std::fs::read_to_string(transactions_path)?)?;
    Ok((artifact, file["transactions"].as_array().ok_or("transactions")?.clone()))
}

fn check_command(artifact_path: &str, transactions_path: &str) -> Res<()> {
    let (artifact, records) = load(artifact_path, transactions_path)?;
    let mut mismatches = 0;
    for record in &records {
        let (fixture, results) = committed(&artifact, record)?;
        let outcome = compare(record, &results);
        let accepted = results.iter().all(Result::is_ok);
        let inputs: Vec<String> = results.iter().map(verdict).collect();
        let name = record["name"].as_str().unwrap_or("?");
        println!("{name}: {} [{}] txid {} -> {outcome}", if accepted { "ACCEPT" } else { "REJECT" }, inputs.join(", "), fixture.tx.id());
        mismatches += usize::from(outcome != "ok");
    }
    println!("\n{} transactions: {} as expected, {mismatches} mismatched", records.len(), records.len() - mismatches);
    if mismatches > 0 { Err("expectation mismatch".into()) } else { Ok(()) }
}

fn measure_command(artifact_path: &str, transactions_path: &str, names: &[String]) -> Res<()> {
    let (artifact, records) = load(artifact_path, transactions_path)?;
    println!("| tx | inputs | outputs | size | compute | transient raw/norm | storage | fee mass | limiting | min fee KAS | fee paid KAS | block limits |");
    println!("|---|---|---|---|---|---|---|---|---|---|---|---|");
    for name in names {
        let record = records.iter().find(|r| r["name"] == name.as_str()).ok_or_else(|| format!("no transaction {name}"))?;
        let (fixture, results) = committed(&artifact, record)?;
        if let Some(Err(reason)) = results.iter().find(|r| r.is_err()) {
            return Err(format!("{name} is not valid: {reason}").into());
        }
        let m = MassReport::of(&fixture)?;
        println!(
            "| {name} | {} | {} | {} | {} | {} / {} | {} | {} | {} | {:.5} | {:.5} | {} |",
            fixture.tx.inputs.len(),
            fixture.tx.outputs.len(),
            m.size,
            m.compute,
            m.transient,
            m.transient_normalized,
            m.storage,
            m.fee_mass,
            m.limiting,
            m.minimum_fee as f64 / 1e8,
            m.fee_paid as f64 / 1e8,
            if m.within_block_limits() { "within" } else { "EXCEEDED" }
        );
    }
    Ok(())
}

fn main() -> Res<()> {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str) {
        Some("covid") => covid_command(),
        Some("check") if args.len() == 3 => check_command(&args[1], &args[2]),
        Some("measure") if args.len() >= 4 => measure_command(&args[1], &args[2], &args[3..]),
        _ => Err("usage: dvault covid | check <artifact> <transactions> | measure <artifact> <transactions> <name>...".into()),
    }
}
