//! The testnet funding wallet: one Schnorr key (testnet coins only) whose
//! P2PK address receives faucet coins and pays A0 and every deposit. The key
//! file is created once and never printed.

use std::path::Path;

use kaspa_addresses::{Address, Version};
use kaspa_consensus_core::config::params::TESTNET_PARAMS;
use kaspa_consensus_core::hashing::covenant_id::covenant_id;
use kaspa_consensus_core::mass::MassCalculator;
use kaspa_consensus_core::sign::sign;
use kaspa_consensus_core::subnets::SUBNETWORK_ID_NATIVE;
use kaspa_consensus_core::tx::{
    CovenantBinding, ScriptPublicKey, SignableTransaction, Transaction, TransactionId,
    TransactionInput, TransactionOutpoint, TransactionOutput, UtxoEntry,
};
use kaspa_txscript::pay_to_address_script;
use lamport_vault_measure::Res;
use secp256k1::{Keypair, SecretKey};
use serde_json::Value;

use crate::node::PREFIX;

pub struct Funder {
    keypair: Keypair,
}

impl Funder {
    /// Loads the key, creating it (random, from the OS) on first use.
    pub fn open(path: &Path) -> Res<Self> {
        if !path.exists() {
            let secret = SecretKey::new(&mut secp256k1::rand::thread_rng());
            std::fs::create_dir_all(path.parent().ok_or("key path")?)?;
            std::fs::write(path, crate::node::to_hex(&secret.secret_bytes()))?;
        }
        let hex = std::fs::read_to_string(path)?;
        let bytes: Vec<u8> = (0..64)
            .step_by(2)
            .map(|i| u8::from_str_radix(&hex.trim()[i..i + 2], 16))
            .collect::<Result<_, _>>()?;
        Ok(Self {
            keypair: Keypair::from_secret_key(
                secp256k1::SECP256K1,
                &SecretKey::from_slice(&bytes)?,
            ),
        })
    }

    pub fn address(&self) -> Address {
        Address::new(
            PREFIX,
            Version::PubKey,
            &self.keypair.x_only_public_key().0.serialize(),
        )
    }

    pub fn script(&self) -> ScriptPublicKey {
        pay_to_address_script(&self.address())
    }

    /// Signs a v1 transaction spending `utxos` (funder outputs) to `outputs`
    /// plus change, paying the minimum relay fee + 10 % (from the official
    /// mass calculator with TESTNET_PARAMS) rounded up to 1,000 sompi.
    pub fn pay(&self, utxos: &[Value], outputs: Vec<TransactionOutput>) -> Res<(Transaction, u64)> {
        self.build(utxos, &[], outputs, &[])
    }

    /// `pay` with funder-owned `explicit` inputs first (e.g. covenant-carrying
    /// outputs at the funder address), and genesis `groups`: each group's
    /// outputs receive the covenant id consensus derives from the authorizing
    /// input's outpoint and the group's outputs (hashing::covenant_id).
    pub fn build(
        &self,
        utxos: &[Value],
        explicit: &[(TransactionInput, UtxoEntry)],
        outputs: Vec<TransactionOutput>,
        groups: &[Group],
    ) -> Res<(Transaction, u64)> {
        let wanted: u64 = outputs.iter().map(|o| o.value).sum();
        let held: u64 = explicit.iter().map(|(_, e)| e.amount).sum();
        let mut fee = 100_000;
        for _ in 0..4 {
            let (plain_inputs, plain_entries) = select(
                utxos,
                (wanted + fee + 20_000_000).saturating_sub(held),
                &self.script(),
            )?;
            let inputs: Vec<_> = explicit
                .iter()
                .map(|(i, _)| i.clone())
                .chain(plain_inputs)
                .collect();
            let entries: Vec<_> = explicit
                .iter()
                .map(|(_, e)| e.clone())
                .chain(plain_entries)
                .collect();
            let total: u64 = entries.iter().map(|e| e.amount).sum();
            let mut all = outputs.clone();
            all.push(TransactionOutput::new(total - wanted - fee, self.script()));
            groups.iter().try_for_each(|g| g.bind(&inputs, &mut all))?;
            let tx = Transaction::new(1, inputs, all, 0, SUBNETWORK_ID_NATIVE, 0, vec![]);
            let signed = sign(SignableTransaction::with_entries(tx, entries), self.keypair);
            let calc = MassCalculator::new_with_consensus_params(&TESTNET_PARAMS);
            let nc = calc.calc_non_contextual_masses(&signed.tx);
            let fee_mass = nc
                .compute_mass
                .max(nc.normalized_transient(&TESTNET_PARAMS.block_mass_limits.cofactors()));
            let needed = (fee_mass * 100 * 11 / 10).div_ceil(1000) * 1000;
            if needed <= fee {
                return Ok((signed.tx, fee));
            }
            fee = needed;
        }
        Err("fee did not converge".into())
    }
}

/// A genesis group: `outputs` bound to a new covenant authorized by input `auth`.
pub struct Group {
    pub auth: u16,
    pub outputs: Vec<usize>,
}

impl Group {
    fn bind(&self, inputs: &[TransactionInput], all: &mut [TransactionOutput]) -> Res<()> {
        let anchor = inputs
            .get(self.auth as usize)
            .ok_or("genesis auth input out of range")?
            .previous_outpoint;
        let members = self
            .outputs
            .iter()
            .map(|&i| {
                all.get(i)
                    .map(|o| (i as u32, o))
                    .ok_or_else(|| "genesis output out of range".into())
            })
            .collect::<Res<Vec<_>>>()?;
        let id = covenant_id(anchor, members.into_iter());
        self.outputs
            .iter()
            .for_each(|&i| all[i].covenant = Some(CovenantBinding::new(self.auth, id)));
        Ok(())
    }
}

/// Plain (covenant-free) funder outputs, oldest first, until `amount` is covered.
fn select(
    utxos: &[Value],
    amount: u64,
    script: &ScriptPublicKey,
) -> Res<(Vec<TransactionInput>, Vec<UtxoEntry>)> {
    let mut inputs = Vec::new();
    let mut entries = Vec::new();
    let mut total = 0;
    for u in utxos.iter().filter(|u| u["covenant_id"].is_null()) {
        if total >= amount {
            break;
        }
        let txid = TransactionId::from_bytes(hex32(&u["txid"])?);
        let value = u["value"].as_u64().ok_or("value")?;
        inputs.push(TransactionInput::new_with_compute_budget(
            TransactionOutpoint::new(txid, u["index"].as_u64().ok_or("index")? as u32),
            vec![],
            0,
            0,
        ));
        entries.push(UtxoEntry::new(
            value,
            script.clone(),
            u["block_daa_score"].as_u64().unwrap_or(0),
            false,
            None,
        ));
        total += value;
    }
    if total < amount {
        return Err(format!("funder holds {total} sompi, needs {amount}").into());
    }
    Ok((inputs, entries))
}

pub fn hex32(v: &Value) -> Res<[u8; 32]> {
    let s = v.as_str().ok_or("expected hex")?.trim_start_matches("0x");
    let bytes: Vec<u8> = (0..s.len())
        .step_by(2)
        .map(|i| u8::from_str_radix(&s[i..i + 2], 16))
        .collect::<Result<_, _>>()?;
    bytes.try_into().map_err(|_| "expected 32 bytes".into())
}
