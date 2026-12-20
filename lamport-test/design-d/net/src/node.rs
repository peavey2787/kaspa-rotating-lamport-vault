//! Connection to a testnet-10 node through the official public resolver, and
//! the read-only queries the harness needs. Every answer is the node's own.

use std::time::Duration;

use kaspa_addresses::{Address, Prefix};
use kaspa_consensus_core::tx::{ScriptPublicKey, Transaction};
use kaspa_rpc_core::api::rpc::RpcApi;
use kaspa_rpc_core::{RpcTransaction, RpcTransactionId};
use kaspa_txscript::extract_script_pub_key_address;
use kaspa_wrpc_client::client::{ConnectOptions, ConnectStrategy};
use kaspa_wrpc_client::prelude::{NetworkId, NetworkType};
use kaspa_wrpc_client::{KaspaRpcClient, Resolver, WrpcEncoding};
use lamport_vault_measure::Res;
use serde_json::{Value, json};

pub const PREFIX: Prefix = Prefix::Testnet;

pub fn network() -> NetworkId {
    NetworkId::with_suffix(NetworkType::Testnet, 10)
}

pub fn address_of(script: &[u8]) -> Res<Address> {
    Ok(extract_script_pub_key_address(
        &ScriptPublicKey::new(0, script.to_vec().into()),
        PREFIX,
    )?)
}

pub struct Node {
    pub client: KaspaRpcClient,
}

impl Node {
    /// Connects to the wRPC (Borsh) node named by `DNET_RPC_URL`, or else
    /// through the official resolver, and refuses any node that is not a
    /// synced testnet-10 node with a UTXO index.
    pub async fn connect() -> Res<Self> {
        let direct = std::env::var("DNET_RPC_URL").ok();
        let client = KaspaRpcClient::new(
            WrpcEncoding::Borsh,
            direct.as_deref(),
            direct.is_none().then(Resolver::default),
            Some(network()),
            None,
        )?;
        let options = ConnectOptions {
            block_async_connect: true,
            connect_timeout: Some(Duration::from_secs(20)),
            strategy: ConnectStrategy::Fallback,
            ..Default::default()
        };
        client.connect(Some(options)).await?;
        let info = client.get_server_info().await?;
        if info.network_id.to_string() != network().to_string()
            || !info.is_synced
            || !info.has_utxo_index
        {
            return Err(format!(
                "node refused: network {} synced {} utxoindex {}",
                info.network_id, info.is_synced, info.has_utxo_index
            )
            .into());
        }
        Ok(Self { client })
    }

    pub fn url(&self) -> String {
        self.client.url().unwrap_or_default()
    }

    pub async fn info(&self) -> Res<Value> {
        let s = self.client.get_server_info().await?;
        let d = self.client.get_block_dag_info().await?;
        let f = self.client.get_fee_estimate().await?;
        Ok(json!({
            "node_url": self.url(),
            "server_version": s.server_version,
            "network_id": s.network_id.to_string(),
            "rpc_api_version": s.rpc_api_version,
            "is_synced": s.is_synced,
            "has_utxo_index": s.has_utxo_index,
            "virtual_daa_score": d.virtual_daa_score,
            "block_count": d.block_count,
            "header_count": d.header_count,
            "difficulty": d.difficulty,
            "past_median_time": d.past_median_time,
            "pruning_point": d.pruning_point_hash.to_string(),
            "sink": d.sink.to_string(),
            "fee_estimate_sompi_per_gram": {
                "priority": f.priority_bucket.feerate,
                "normal": f.normal_buckets.first().map(|b| b.feerate),
                "low": f.low_buckets.first().map(|b| b.feerate),
            },
        }))
    }

    /// Sweep-eligibility evidence (rule E, dwallet/finality.py), read in the
    /// order the rule needs: server identity, then the pruning point and its
    /// header DAA score, and only then the UTXO-index entries.
    pub async fn evidence(&self, scripts: &[Vec<u8>]) -> Res<Value> {
        let s = self.client.get_server_info().await?;
        let pruning_point = self.client.get_block_dag_info().await?.pruning_point_hash;
        let header = self.client.get_block(pruning_point, false).await?.header;
        Ok(json!({
            "node_url": self.url(),
            "network_id": s.network_id.to_string(),
            "is_synced": s.is_synced,
            "has_utxo_index": s.has_utxo_index,
            "pruning_point_hash": pruning_point.to_string(),
            "pruning_point_daa_score": header.daa_score,
            "utxos": self.utxos(scripts).await?,
        }))
    }

    pub async fn virtual_daa(&self) -> Res<u64> {
        Ok(self.client.get_block_dag_info().await?.virtual_daa_score)
    }

    /// Unspent outputs locked to `scripts`, as the node's UTXO index reports them.
    pub async fn utxos(&self, scripts: &[Vec<u8>]) -> Res<Vec<Value>> {
        let addresses = scripts
            .iter()
            .map(|s| address_of(s))
            .collect::<Res<Vec<_>>>()?;
        let entries = self.client.get_utxos_by_addresses(addresses).await?;
        Ok(entries
            .iter()
            .map(|e| {
                json!({
                    "address": e.address.as_ref().map(|a| a.to_string()),
                    "txid": e.outpoint.transaction_id.to_string(),
                    "index": e.outpoint.index,
                    "value": e.utxo_entry.amount,
                    "script_hex": to_hex(e.utxo_entry.script_public_key.script()),
                    "block_daa_score": e.utxo_entry.block_daa_score,
                    "covenant_id": e.utxo_entry.covenant_id.map(|c| c.to_string()),
                })
            })
            .collect())
    }

    pub async fn in_mempool(&self, txid: RpcTransactionId) -> Res<Option<Value>> {
        match self.client.get_mempool_entry(txid, true, false).await {
            Ok(entry) => Ok(Some(
                json!({"fee": entry.fee, "is_orphan": entry.is_orphan}),
            )),
            Err(e) if e.to_string().to_lowercase().contains("not found") => Ok(None),
            Err(e) => Err(e.into()),
        }
    }

    /// Mempool transactions (orphans included) spending outputs locked to
    /// `script`: each spender's txid and the outpoints it consumes.
    pub async fn spenders(&self, script: &[u8]) -> Res<Vec<Value>> {
        let entries = self
            .client
            .get_mempool_entries_by_addresses(vec![address_of(script)?], true, false)
            .await?;
        let mut out = Vec::new();
        for entry in entries.into_iter().flat_map(|e| e.sending) {
            let txid = Transaction::try_from(entry.transaction.clone())?
                .id()
                .to_string();
            let spends: Vec<String> = entry
                .transaction
                .inputs
                .iter()
                .map(|i| {
                    format!(
                        "{}:{}",
                        i.previous_outpoint.transaction_id, i.previous_outpoint.index
                    )
                })
                .collect();
            out.push(json!({"txid": txid, "spends": spends, "is_orphan": entry.is_orphan}));
        }
        Ok(out)
    }

    /// The node's verdict: Ok(txid) or Err(its rejection message, verbatim).
    pub async fn submit(&self, tx: RpcTransaction) -> Res<Result<String, String>> {
        match self.client.submit_transaction(tx, false).await {
            Ok(id) => Ok(Ok(id.to_string())),
            Err(e) => Ok(Err(e.to_string())),
        }
    }
}

pub fn to_hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}
