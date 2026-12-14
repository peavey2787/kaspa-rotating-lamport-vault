//! `dnet cov`: a funder-signed (P2PK) transaction whose outputs may carry
//! covenant bindings, for the covenant merge experiments. TESTNET ONLY.
//!
//! spec.json:
//!   {"inputs":  [{"txid", "index", "value", "covenant_id", "block_daa_score"}],   funder-owned, spent first
//!    "outputs": [{"script_hex" | "funder": true, "value",
//!                 "covenant_id": hex, "auth": n         (a binding with a fixed id: continuation or forged genesis)
//!                 | "group": k, "auth": n }],           (genesis group k, id derived by consensus hashing)
//!    "dry_run": bool}
//! Plain funder outputs pay the fee; change is appended last, without a covenant.

use std::collections::BTreeMap;
use std::path::Path;

use kaspa_consensus_core::tx::{
    CovenantBinding, ScriptPublicKey, TransactionId, TransactionInput, TransactionOutpoint,
    TransactionOutput, UtxoEntry,
};

use kaspa_rpc_core::{RpcHash as Hash, RpcTransaction};
use lamport_vault_measure::Res;
use serde_json::{Value, json};

use crate::funder::{Funder, Group, hex32};
use crate::node::{Node, to_hex};

fn explicit_input(funder: &Funder, v: &Value) -> Res<(TransactionInput, UtxoEntry)> {
    let outpoint = TransactionOutpoint::new(
        TransactionId::from_bytes(hex32(&v["txid"])?),
        v["index"].as_u64().ok_or("index")? as u32,
    );
    let covenant = v["covenant_id"]
        .as_str()
        .map(|_| hex32(&v["covenant_id"]).map(Hash::from_bytes))
        .transpose()?;
    let entry = UtxoEntry::new(
        v["value"].as_u64().ok_or("value")?,
        funder.script(),
        v["block_daa_score"].as_u64().unwrap_or(0),
        false,
        covenant,
    );
    Ok((
        TransactionInput::new_with_compute_budget(outpoint, vec![], 0, 0),
        entry,
    ))
}

fn output(funder: &Funder, v: &Value) -> Res<TransactionOutput> {
    let script = match v["script_hex"].as_str() {
        Some(s) => ScriptPublicKey::new(0, crate::hex(s)?.into()),
        None => funder.script(),
    };
    let mut out = TransactionOutput::new(v["value"].as_u64().ok_or("value")?, script);
    if v["covenant_id"].is_string() {
        out.covenant = Some(CovenantBinding::new(
            v["auth"].as_u64().ok_or("auth")? as u16,
            Hash::from_bytes(hex32(&v["covenant_id"])?),
        ));
    }
    Ok(out)
}

fn groups(outputs: &[Value]) -> Res<Vec<Group>> {
    let mut by_group: BTreeMap<u64, Group> = BTreeMap::new();
    for (i, v) in outputs
        .iter()
        .enumerate()
        .filter(|(_, v)| v["group"].is_u64())
    {
        let auth = v["auth"].as_u64().ok_or("auth")? as u16;
        let group = by_group
            .entry(v["group"].as_u64().ok_or("group")?)
            .or_insert(Group {
                auth,
                outputs: vec![],
            });
        if group.auth != auth {
            return Err("one genesis group, one authorizing input".into());
        }
        group.outputs.push(i);
    }
    Ok(by_group.into_values().collect())
}

pub async fn cov(keyfile: &str, spec_path: &str) -> Res<Value> {
    let funder = Funder::open(Path::new(keyfile))?;
    let spec: Value = serde_json::from_str(&std::fs::read_to_string(spec_path)?)?;
    let empty = vec![];
    let explicit = spec["inputs"]
        .as_array()
        .unwrap_or(&empty)
        .iter()
        .map(|v| explicit_input(&funder, v))
        .collect::<Res<Vec<_>>>()?;
    let wanted = spec["outputs"].as_array().ok_or("outputs")?;
    let outputs = wanted
        .iter()
        .map(|v| output(&funder, v))
        .collect::<Res<Vec<_>>>()?;
    let node = Node::connect().await?;
    let utxos = node.utxos(&[funder.script().script().to_vec()]).await?;
    let (tx, fee) = funder.build(&utxos, &explicit, outputs, &groups(wanted)?)?;
    let mut out = json!({
        "local_txid": tx.id().to_string(), "fee": fee, "node_url": node.url(),
        "inputs": tx.inputs.iter().map(|i| format!("{}:{}", i.previous_outpoint.transaction_id, i.previous_outpoint.index)).collect::<Vec<_>>(),
        "outputs": tx.outputs.iter().map(|o| json!({"value": o.value, "script_hex": to_hex(o.script_public_key.script()),
            "covenant_id": o.covenant.map(|c| c.covenant_id.to_string()), "auth": o.covenant.map(|c| c.authorizing_input)})).collect::<Vec<_>>(),
    });
    if !spec["dry_run"].as_bool().unwrap_or(false) {
        out["node"] = match node.submit(RpcTransaction::from(&tx)).await? {
            Ok(id) => json!({"accepted": true, "txid": id}),
            Err(e) => json!({"accepted": false, "error": e}),
        };
    }
    Ok(out)
}
