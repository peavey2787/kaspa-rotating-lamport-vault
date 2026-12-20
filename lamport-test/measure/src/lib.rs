//! Shared analysis code for the Lamport vault: builds a transaction from a
//! debugger-format test case and runs it through the official Kaspa engine
//! and mass calculator (kaspa-txscript 2.2.0, kaspa-consensus-core 2.1.0).
//! Analysis tooling only; the contract is the .sil.

pub mod design_d;
pub mod execution;
pub mod fixture;
pub mod mass_report;
pub mod v5key;

pub type Res<T> = Result<T, Box<dyn std::error::Error>>;
