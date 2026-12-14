//! Wallet backend: validates one vault transaction with the official Kaspa
//! engine and mass calculator and reports it as JSON. Analysis and test
//! tooling only; the contract is the .sil.
//!
//! Usage: vault-exec <artifact.json>   (request on stdin)
//! Request: {"mode": "preflight" | "execute", "case": <debugger test case>}
//!
//! preflight: no script execution. Masses and minimum fee of the case as
//!   given (the wallet passes a placeholder witness of the real size, before
//!   any signature exists), with the compute budget at PREFLIGHT_BUDGET, an
//!   upper bound for the v5 vault (it commits 133-134), so the fee is not
//!   underestimated.
//! execute: full script validation of the active input under the smallest
//!   covering compute budget, then masses, fee and the v1 transaction id.

use std::io::Read;

use kaspa_consensus_core::mass::ComputeBudget;
use lamport_vault_measure::Res;
use lamport_vault_measure::execution::commit_budget;
use lamport_vault_measure::fixture::{Fixture, build_fixture};
use lamport_vault_measure::mass_report::MassReport;
use serde_json::{Value, json};
use silverscript_abi::SilAbiArtifact;

const PREFLIGHT_BUDGET: ComputeBudget = ComputeBudget(200);

fn masses_json(fixture: &Fixture, budget: ComputeBudget) -> Res<Value> {
    let masses = MassReport::of(fixture)?;
    Ok(json!({
        "ok": true,
        "error": null,
        "txid": fixture.tx.id().to_string(),
        "compute_budget": budget.value(),
        "signature_script_bytes": fixture.tx.inputs[fixture.active].signature_script.len(),
        "size": masses.size,
        "compute_mass": masses.compute,
        "transient_mass": masses.transient,
        "normalized_transient_mass": masses.transient_normalized,
        "storage_mass": masses.storage,
        "fee_mass": masses.fee_mass,
        "minimum_fee": masses.minimum_fee,
        "fee_paid": masses.fee_paid,
        "within_mass_limits": masses.within_block_limits(),
    }))
}

fn preflight(artifact: &SilAbiArtifact, case: &Value) -> Res<Value> {
    masses_json(&build_fixture(artifact, case, PREFLIGHT_BUDGET)?, PREFLIGHT_BUDGET)
}

fn execute(artifact: &SilAbiArtifact, case: &Value) -> Res<Value> {
    match commit_budget(artifact, case)? {
        Err(reason) => Ok(json!({ "ok": false, "error": reason })),
        Ok(committed) => {
            let mut out = masses_json(&committed.fixture, committed.budget)?;
            out["script_units"] = json!(committed.used.0);
            Ok(out)
        }
    }
}

fn main() -> Res<()> {
    let argv: Vec<String> = std::env::args().collect();
    let [_, artifact_path] = argv.as_slice() else {
        return Err("usage: vault-exec <artifact.json>  (request JSON on stdin)".into());
    };
    let artifact: SilAbiArtifact = serde_json::from_str(&std::fs::read_to_string(artifact_path)?)?;
    let mut request = String::new();
    std::io::stdin().read_to_string(&mut request)?;
    let request: Value = serde_json::from_str(&request)?;
    let out = match request["mode"].as_str() {
        Some("preflight") => preflight(&artifact, &request["case"])?,
        Some("execute") => execute(&artifact, &request["case"])?,
        _ => return Err("mode must be preflight or execute".into()),
    };
    println!("{out}");
    Ok(())
}
