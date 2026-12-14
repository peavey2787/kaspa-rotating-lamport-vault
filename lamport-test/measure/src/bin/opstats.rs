//! Opcode histogram of a compiled SilverScript artifact's redeem script, using
//! the official kaspa-txscript parser. Analysis tooling only.
//!
//! Usage: opstats <artifact.json>

use std::collections::BTreeMap;
use std::error::Error;

use kaspa_consensus_core::hashing::sighash::SigHashReusedValuesUnsync;
use kaspa_consensus_core::tx::PopulatedTransaction;
use kaspa_txscript::parse_script;
use serde_json::Value;

/// Encoded size of one opcode: prefix byte, push-length field, pushed data.
fn encoded_len(value: u8, data_len: usize) -> usize {
    let length_field = match value {
        0x4c => 1,
        0x4d => 2,
        0x4e => 4,
        _ => 0,
    };
    1 + length_field + data_len
}

fn main() -> Result<(), Box<dyn Error>> {
    let path = std::env::args().nth(1).ok_or("usage: opstats <artifact.json>")?;
    let artifact: Value = serde_json::from_str(&std::fs::read_to_string(path)?)?;
    let contract = artifact["contracts"].as_object().and_then(|c| c.values().next()).ok_or("no contract")?;
    let bytecode: Vec<u8> =
        contract["compiled"]["bytecode"].as_array().ok_or("no bytecode")?.iter().map(|b| b.as_u64().unwrap_or(0) as u8).collect();

    let mut stats: BTreeMap<String, (usize, usize)> = BTreeMap::new();
    for opcode in parse_script::<PopulatedTransaction<'_>, SigHashReusedValuesUnsync>(&bytecode) {
        let opcode = opcode?;
        let name = if opcode.is_push_opcode() { format!("push<{:#04x}>", opcode.value()) } else { opcode.to_string() };
        let entry = stats.entry(name).or_default();
        entry.0 += 1;
        entry.1 += encoded_len(opcode.value(), opcode.get_data().len());
    }
    let mut rows: Vec<_> = stats.into_iter().collect();
    rows.sort_by_key(|row| std::cmp::Reverse(row.1.1));
    println!("{:<28} {:>8} {:>8}", "opcode", "count", "bytes");
    for (name, (count, bytes)) in &rows {
        println!("{name:<28} {count:>8} {bytes:>8}");
    }
    println!("distinct opcodes {}", rows.len());
    println!("total bytes {}", bytecode.len());
    Ok(())
}
