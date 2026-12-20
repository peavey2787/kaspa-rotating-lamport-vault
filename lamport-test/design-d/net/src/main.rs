//! dnet: Design D (experimental) testnet-10 harness. TESTNET ONLY.
//!
//!   dnet info                                   node identity, sync, DAG, fee estimate, parameter check
//!   dnet funder   <keyfile>                     funding address (key created on first use)
//!   dnet address  <script_hex>                  testnet address of a script public key
//!   dnet utxos    <script_hex>...               UTXO-index entries (with covenant ids)
//!   dnet evidence <script_hex>...               sweep-eligibility evidence: server identity, pruning
//!                                               point DAA score, then UTXO-index entries (rule E)
//!   dnet mempool  <txid>                        mempool entry or null
//!   dnet spenders <script_hex>                  mempool txs (orphans too) spending outputs of that script
//!   dnet pay      <keyfile> <outputs.json>      funder pays [{script_hex, value}] (+ change); submits
//!   dnet cov      <keyfile> <spec.json>       funder-signed tx with covenant bindings (src/covtx.rs); submits
//!   dnet submit   <artifact> <record.json> [--dry-run]
//!                                               builds a Design D record (shared builder), reports the
//!                                               LOCAL verdict and masses, then submits it to the node
//!                                               whatever the local verdict, and prints the node's answer
//!
//! DNET_RPC_URL=<wrpc borsh url> uses that node instead of the public resolver.
//! Output is one JSON object on stdout. The node's rejection text is printed verbatim.

mod covtx;
mod funder;
mod node;

use std::path::Path;
use std::time::Instant;

use kaspa_consensus_core::config::params::{MAINNET_PARAMS, TESTNET_PARAMS};
use kaspa_consensus_core::mass::{ScriptUnits, SigopCount};
use kaspa_consensus_core::tx::{ScriptPublicKey, TransactionOutput};
use kaspa_rpc_core::{RpcHash, RpcTransaction};
use lamport_vault_measure::Res;
use lamport_vault_measure::design_d::{committed_with, verdict};
use lamport_vault_measure::mass_report::MassReport;
use serde_json::{Value, json};
use silverscript_abi::SilAbiArtifact;

use crate::funder::{Funder, hex32};
use crate::node::{Node, to_hex};

/// Budget committed for an input that fails locally, so a node executes it up
/// to the rejecting rule (a failing Lamport check was seen using up to 262,349 script units; a genuine
/// sweep input commits up to 135 budget units, i.e. about 1.35 million).
const FAILING_INPUT_UNITS: ScriptUnits = ScriptUnits(2_000_000);

pub(crate) fn hex(s: &str) -> Res<Vec<u8>> {
    let s = s.trim_start_matches("0x");
    Ok((0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16))
        .collect::<Result<_, _>>()?)
}

fn read_json(path: &str) -> Res<Value> {
    Ok(serde_json::from_str(&std::fs::read_to_string(path)?)?)
}

/// The mass parameters the measurement code assumes (MAINNET_PARAMS) against TESTNET_PARAMS.
fn parameter_check() -> Value {
    let (m, t) = (&MAINNET_PARAMS, &TESTNET_PARAMS);
    let same = m.mass_per_tx_byte == t.mass_per_tx_byte
        && m.mass_per_script_pub_key_byte == t.mass_per_script_pub_key_byte
        && m.mass_per_sig_op == t.mass_per_sig_op
        && m.storage_mass_parameter == t.storage_mass_parameter
        && m.block_mass_limits.compute == t.block_mass_limits.compute
        && m.block_mass_limits.transient == t.block_mass_limits.transient
        && m.block_mass_limits.storage == t.block_mass_limits.storage
        && m.max_signature_script_len == t.max_signature_script_len
        && m.max_script_public_key_len == t.max_script_public_key_len
        && m.max_tx_inputs == t.max_tx_inputs;
    json!({
        "testnet_net": t.net.to_string(),
        "mass_parameters_equal_mainnet": same,
        "block_mass_limits": {"compute": t.block_mass_limits.compute, "transient": t.block_mass_limits.transient, "storage": t.block_mass_limits.storage},
        "max_signature_script_len": t.max_signature_script_len,
        "max_tx_inputs": t.max_tx_inputs,
    })
}

async fn submit_record(artifact_path: &str, record_path: &str, dry_run: bool) -> Res<Value> {
    let artifact: SilAbiArtifact = serde_json::from_str(&std::fs::read_to_string(artifact_path)?)?;
    let record = read_json(record_path)?;
    let started = Instant::now();
    let (mut fixture, results) = committed_with(&artifact, &record, FAILING_INPUT_UNITS)?;
    let validate_ms = started.elapsed().as_secs_f64() * 1e3;
    let local: Vec<String> = results.iter().map(verdict).collect();
    let version0 = fixture.tx.version == 0;
    if version0 {
        // A version-0 transaction carries sig-op counts, not compute budgets.
        fixture
            .tx
            .inputs
            .iter_mut()
            .for_each(|i| i.compute_commit = SigopCount(1).into());
        fixture.tx.finalize();
    }
    let mass = (!version0).then(|| MassReport::of(&fixture).ok()).flatten().map(|m| {
        json!({"size": m.size, "compute": m.compute, "transient": m.transient, "transient_normalized": m.transient_normalized,
               "storage": m.storage, "fee_mass": m.fee_mass, "minimum_fee": m.minimum_fee, "fee_paid": m.fee_paid,
               "within_block_limits": m.within_block_limits()})
    });
    let mut out = json!({
        "name": record["name"], "local_txid": fixture.tx.id().to_string(), "local_inputs": local,
        "local_accept": results.iter().all(Result::is_ok), "mass": mass,
        "timing_ms": {"build_and_validate": validate_ms},
        "budgets": fixture.tx.inputs.iter().map(|i| i.compute_commit.compute_budget().map(u64::from)).collect::<Vec<_>>(),
    });
    if !dry_run {
        let connecting = Instant::now();
        let node = Node::connect().await?;
        out["timing_ms"]["connect"] = json!(connecting.elapsed().as_secs_f64() * 1e3);
        let submitting = Instant::now();
        let answer = node.submit(RpcTransaction::from(&fixture.tx)).await?;
        out["timing_ms"]["submit_to_mempool_answer"] =
            json!(submitting.elapsed().as_secs_f64() * 1e3);
        out["answered_unix"] = json!(
            std::time::SystemTime::now()
                .duration_since(std::time::UNIX_EPOCH)?
                .as_secs_f64()
        );
        out["node_url"] = json!(node.url());
        out["node"] = match answer {
            Ok(id) => json!({"accepted": true, "txid": id}),
            Err(reason) => json!({"accepted": false, "error": reason}),
        };
    }
    Ok(out)
}

async fn pay(keyfile: &str, outputs_path: &str) -> Res<Value> {
    let funder = Funder::open(Path::new(keyfile))?;
    let node = Node::connect().await?;
    let utxos = node.utxos(&[funder.script().script().to_vec()]).await?;
    let wanted = read_json(outputs_path)?;
    let outputs = wanted
        .as_array()
        .ok_or("outputs")?
        .iter()
        .map(|o| {
            Ok(TransactionOutput::new(
                o["value"].as_u64().ok_or("value")?,
                ScriptPublicKey::new(
                    0,
                    hex(o["script_hex"].as_str().ok_or("script_hex")?)?.into(),
                ),
            ))
        })
        .collect::<Res<Vec<_>>>()?;
    let (tx, fee) = funder.pay(&utxos, outputs)?;
    let answer = node.submit(RpcTransaction::from(&tx)).await?;
    Ok(json!({
        "local_txid": tx.id().to_string(), "fee": fee, "node_url": node.url(),
        "outputs": tx.outputs.iter().map(|o| json!({"value": o.value, "script_hex": to_hex(o.script_public_key.script())})).collect::<Vec<_>>(),
        "node": match answer { Ok(id) => json!({"accepted": true, "txid": id}), Err(e) => json!({"accepted": false, "error": e}) },
    }))
}

async fn run(args: &[String]) -> Res<Value> {
    let arg = |i: usize| args.get(i).map(String::as_str).ok_or("missing argument");
    match arg(0)? {
        "info" => {
            let node = Node::connect().await?;
            Ok(json!({"node": node.info().await?, "parameters": parameter_check()}))
        }
        "funder" => {
            let f = Funder::open(Path::new(arg(1)?))?;
            Ok(
                json!({"address": f.address().to_string(), "script_hex": to_hex(f.script().script())}),
            )
        }
        "address" => Ok(json!({"address": node::address_of(&hex(arg(1)?)?)?.to_string()})),
        "utxos" => {
            let node = Node::connect().await?;
            let scripts = args[1..].iter().map(|s| hex(s)).collect::<Res<Vec<_>>>()?;
            Ok(
                json!({"virtual_daa_score": node.virtual_daa().await?, "utxos": node.utxos(&scripts).await?, "node_url": node.url()}),
            )
        }
        "evidence" => {
            let node = Node::connect().await?;
            let scripts = args[1..].iter().map(|s| hex(s)).collect::<Res<Vec<_>>>()?;
            node.evidence(&scripts).await
        }
        "mempool" => {
            let node = Node::connect().await?;
            Ok(
                json!({"entry": node.in_mempool(RpcHash::from_bytes(hex32(&json!(arg(1)?))?)).await?}),
            )
        }
        "spenders" => {
            let node = Node::connect().await?;
            Ok(json!({"spenders": node.spenders(&hex(arg(1)?)?).await?, "node_url": node.url()}))
        }
        "pay" => pay(arg(1)?, arg(2)?).await,
        "cov" => covtx::cov(arg(1)?, arg(2)?).await,
        "submit" => {
            submit_record(
                arg(1)?,
                arg(2)?,
                args.get(3).is_some_and(|a| a == "--dry-run"),
            )
            .await
        }
        other => Err(format!("unknown command {other}").into()),
    }
}

#[tokio::main]
async fn main() -> std::process::ExitCode {
    let args: Vec<String> = std::env::args().skip(1).collect();
    match run(&args).await {
        Ok(v) => {
            println!("{v}");
            std::process::ExitCode::SUCCESS
        }
        Err(e) => {
            println!("{}", json!({"error": e.to_string()}));
            std::process::ExitCode::FAILURE
        }
    }
}
