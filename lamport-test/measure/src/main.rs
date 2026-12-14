//! Measures one debugger test case of the Lamport vault with the official Kaspa
//! engine and mass calculator. Analysis tooling only; the contract is the .sil.
//!
//! Usage: lamport-vault-measure <artifact.json> <test-file.json> <test-name>

use kaspa_consensus_core::config::params::MAINNET_PARAMS;
use lamport_vault_measure::Res;
use lamport_vault_measure::execution::{Committed, commit_budget, median_execution_micros};
use lamport_vault_measure::mass_report::MassReport;
use serde_json::Value;
use silverscript_abi::SilAbiArtifact;

/// Timed engine executions per measurement; the median is reported.
const TIMING_RUNS: usize = 15;

fn percent(part: u64, whole: u64) -> f64 {
    part as f64 * 100.0 / whole as f64
}

fn report(committed: &Committed, masses: &MassReport, micros: u128) {
    let fixture = &committed.fixture;
    let limits = &masses.limits;
    let sig_len = fixture.tx.inputs[fixture.active].signature_script.len();
    println!("redeem script bytes            {}", fixture.redeem.len());
    println!("signature script bytes         {sig_len}  (consensus max {})", MAINNET_PARAMS.max_signature_script_len);
    println!("serialized tx size (estimated) {}", masses.size);
    println!("script units used              {}", committed.used.0);
    println!("compute budget committed       {}", committed.budget.value());
    println!("compute mass                   {}", masses.compute);
    println!("  size term                    {}", masses.terms.size);
    println!("  output spk term              {}", masses.terms.spk);
    println!("  compute budget term          {}", masses.terms.budget);
    println!("transient mass (raw/normalized) {} / {}", masses.transient, masses.transient_normalized);
    println!("storage mass                   {}", masses.storage);
    println!("block mass limits              {limits:?}");
    println!(
        "block share compute/transient/storage {:.1}% / {:.1}% / {:.1}%",
        percent(masses.compute, limits.compute),
        percent(masses.transient, limits.transient),
        percent(masses.storage, limits.storage)
    );
    println!("fee-relevant mass              {}  (limiting: {})", masses.fee_mass, masses.limiting);
    println!("minimum relay fee (sompi)      {}  = {:.8} KAS", masses.minimum_fee, masses.minimum_fee as f64 / 1e8);
    println!("fee paid by fixture (sompi)    {}", masses.fee_paid);
    println!("validation wall-clock (median) {:.3} ms over {TIMING_RUNS} runs", micros as f64 / 1000.0);
}

fn main() -> Res<()> {
    let argv: Vec<String> = std::env::args().collect();
    let [_, artifact_path, test_path, name] = argv.as_slice() else {
        return Err("usage: lamport-vault-measure <artifact.json> <test-file.json> <test-name>".into());
    };
    let artifact: SilAbiArtifact = serde_json::from_str(&std::fs::read_to_string(artifact_path)?)?;
    let tests: Value = serde_json::from_str(&std::fs::read_to_string(test_path)?)?;
    let case = tests["tests"].as_array().ok_or("tests")?.iter().find(|t| t["name"] == name.as_str()).ok_or("test not found")?;
    let committed = commit_budget(&artifact, case)?.map_err(|reason| format!("{name} does not validate: {reason}"))?;
    let masses = MassReport::of(&committed.fixture)?;
    let micros = median_execution_micros(&committed, TIMING_RUNS)?;
    report(&committed, &masses, micros);
    Ok(())
}
