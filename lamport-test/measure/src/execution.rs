//! Script validation of the active vault input, exactly as consensus
//! `check_scripts_sequential` runs it: covenant context from the transaction,
//! `EngineFlags::default()` (mainnet `mass_per_sig_op`), and a script-unit
//! limit of the committed compute budget plus the free per-input allowance.

use std::time::Instant;

use kaspa_consensus_core::hashing::sighash::SigHashReusedValuesUnsync;
use kaspa_consensus_core::mass::ComputeBudget;
use kaspa_consensus_core::mass::ScriptUnits;
use kaspa_consensus_core::tx::PopulatedTransaction;
use kaspa_txscript::caches::Cache;
use kaspa_txscript::covenants::CovenantsContext;
use kaspa_txscript::{EngineCtx, EngineFlags, TxScriptEngine};
use serde_json::Value;
use silverscript_abi::SilAbiArtifact;

use crate::Res;
use crate::fixture::{Fixture, build_fixture};

/// Runs the active input's script; a validation failure is `Err(reason)`.
pub fn execute(fixture: &Fixture, limit: ScriptUnits) -> Result<ScriptUnits, String> {
    execute_input(fixture, fixture.active, limit)
}

/// Runs input `index`'s script; a validation failure is `Err(reason)`.
/// Covenant-rule failures (`CovenantsContext::from_tx`) are prefixed "covenant rules:".
pub fn execute_input(fixture: &Fixture, index: usize, limit: ScriptUnits) -> Result<ScriptUnits, String> {
    let populated = PopulatedTransaction::new(&fixture.tx, fixture.utxos.clone());
    let cache = Cache::new(16);
    let reused = SigHashReusedValuesUnsync::new();
    let cov_ctx = CovenantsContext::from_tx(&populated).map_err(|e| format!("covenant rules: {e}"))?;
    let ctx = EngineCtx::new(&cache).with_reused(&reused).with_covenants_ctx(&cov_ctx);
    let input = &fixture.tx.inputs[index];
    let utxo = &fixture.utxos[index];
    let mut vm =
        TxScriptEngine::from_transaction_input_with_script_units_limit(&populated, input, index, utxo, ctx, EngineFlags::default(), limit);
    vm.execute().map_err(|e| format!("script: {e}"))?;
    Ok(vm.used_script_units())
}

/// The limit consensus applies: the active input's committed budget plus the free per-input allowance.
pub fn committed_limit(fixture: &Fixture) -> ScriptUnits {
    fixture.tx.inputs[fixture.active].compute_commit.allowed_script_units()
}

pub struct Committed {
    pub fixture: Fixture,
    pub used: ScriptUnits,
    pub budget: ComputeBudget,
    pub limit: ScriptUnits,
}

/// Probes the script units the case needs, commits the smallest covering
/// budget, and re-validates under exactly that limit. `Ok(Err(reason))` is a
/// validation failure; `Err` is a malformed case.
pub fn commit_budget(artifact: &SilAbiArtifact, case: &Value) -> Res<Result<Committed, String>> {
    let probe = build_fixture(artifact, case, ComputeBudget(0))?;
    let used = match execute(&probe, ScriptUnits(u64::MAX)) {
        Ok(used) => used,
        Err(reason) => return Ok(Err(reason)),
    };
    let budget = ComputeBudget::checked_covering_script_units(used).ok_or("required compute budget exceeds the u16 field")?;
    let fixture = build_fixture(artifact, case, budget)?;
    let limit = committed_limit(&fixture);
    let used_final = execute(&fixture, limit).map_err(|e| format!("re-validation under the committed budget failed: {e}"))?;
    if used_final != used {
        return Err("script units depend on the committed budget".into());
    }
    Ok(Ok(Committed { fixture, used, budget, limit }))
}

/// Median wall-clock time of one full script validation of the active input.
pub fn median_execution_micros(committed: &Committed, runs: usize) -> Res<u128> {
    let mut samples = Vec::with_capacity(runs);
    for _ in 0..runs {
        let start = Instant::now();
        execute(&committed.fixture, committed.limit)?;
        samples.push(start.elapsed().as_micros());
    }
    samples.sort_unstable();
    Ok(samples[runs / 2])
}
