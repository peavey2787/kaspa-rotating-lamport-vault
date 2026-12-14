//! Masses, mempool minimum fee and block-limit check of one transaction,
//! from the official `MassCalculator` with `MAINNET_PARAMS`.

use kaspa_consensus_core::config::params::MAINNET_PARAMS;
use kaspa_consensus_core::mass::units::GRAMS_PER_COMPUTE_BUDGET_UNIT;
use kaspa_consensus_core::mass::{BlockMassLimits, MassCalculator, transaction_estimated_serialized_size};
use kaspa_consensus_core::tx::{PopulatedTransaction, Transaction};

use crate::Res;
use crate::fixture::Fixture;

/// Minimum relay fee, sompi per 1000 grams: rusty-kaspa 2.1.0
/// mining/src/mempool/config.rs DEFAULT_MINIMUM_RELAY_TRANSACTION_FEE.
pub const MINIMUM_RELAY_FEE_PER_KG: u64 = 100_000;

/// Compute mass recomputed term by term from the consensus parameters
/// (size, output script public keys, compute budget); `MassReport::of`
/// checks it against the official MassCalculator total.
pub struct ComputeTerms {
    pub size: u64,
    pub spk: u64,
    pub budget: u64,
}

impl ComputeTerms {
    fn of(tx: &Transaction) -> Self {
        let params = &MAINNET_PARAMS;
        let spk_bytes: u64 = tx.outputs.iter().map(|o| 2 + o.script_public_key.script().len() as u64).sum();
        let budget_units: u64 = tx.inputs.iter().filter_map(|i| i.compute_commit.compute_budget()).map(u64::from).sum();
        Self {
            size: transaction_estimated_serialized_size(tx) * params.mass_per_tx_byte,
            spk: spk_bytes * params.mass_per_script_pub_key_byte,
            budget: budget_units * GRAMS_PER_COMPUTE_BUDGET_UNIT,
        }
    }

    fn total(&self) -> u64 {
        self.size + self.spk + self.budget
    }
}

pub struct MassReport {
    pub size: u64,
    pub terms: ComputeTerms,
    pub compute: u64,
    pub transient: u64,
    pub transient_normalized: u64,
    pub storage: u64,
    pub fee_mass: u64,
    pub limiting: &'static str,
    pub minimum_fee: u64,
    pub fee_paid: u64,
    pub limits: BlockMassLimits,
}

impl MassReport {
    pub fn of(fixture: &Fixture) -> Res<Self> {
        let params = &MAINNET_PARAMS;
        let limits = params.block_mass_limits;
        let calc = MassCalculator::new_with_consensus_params(params);
        let nc = calc.calc_non_contextual_masses(&fixture.tx);
        let populated = PopulatedTransaction::new(&fixture.tx, fixture.utxos.clone());
        let storage = calc.calc_contextual_masses(&populated).ok_or("storage mass incomputable")?.storage_mass;
        let terms = ComputeTerms::of(&fixture.tx);
        if terms.total() != nc.compute_mass {
            return Err(format!("compute mass terms {} != calculator {}", terms.total(), nc.compute_mass).into());
        }
        let transient_normalized = nc.normalized_transient(&limits.cofactors());
        // rusty-kaspa mining/src/mempool/check_transaction_standard.rs: fee mass is
        // max(compute, normalized transient); storage mass has no relay-fee floor.
        let fee_mass = nc.compute_mass.max(transient_normalized);
        let inputs: u64 = fixture.utxos.iter().map(|u| u.amount).sum();
        let outputs: u64 = fixture.tx.outputs.iter().map(|o| o.value).sum();
        Ok(Self {
            size: transaction_estimated_serialized_size(&fixture.tx),
            terms,
            compute: nc.compute_mass,
            transient: nc.transient_mass,
            transient_normalized,
            storage,
            fee_mass,
            limiting: if nc.compute_mass >= transient_normalized { "compute" } else { "transient" },
            minimum_fee: fee_mass * MINIMUM_RELAY_FEE_PER_KG / 1000,
            fee_paid: inputs.checked_sub(outputs).ok_or("outputs exceed inputs")?,
            limits,
        })
    }

    /// rusty-kaspa mining/src/mempool/check_transaction_limits.rs: each
    /// dimension within the block limit.
    pub fn within_block_limits(&self) -> bool {
        self.compute <= self.limits.compute && self.transient <= self.limits.transient && self.storage <= self.limits.storage
    }
}
