//! Independent reference implementation of the v5 Lamport hash-list key format
//! (lamport-test/fee-study/V5-KEY-FORMAT.md), written from that specification,
//! not from the Python oracle or the contract. Analysis tooling only.
//!
//! Usage:
//!   v5ref kat                  print the specification's known-answer values
//!   v5ref wallet-kat           print the wallet-derivation known-answer values (section 2.2)
//!   v5ref check <cases.json>   differential check against the Python oracle

use lamport_vault_measure::Res;
use lamport_vault_measure::v5key::{
    H32, NEXT_SUFFIX, TEST_SEED, chunk_roots, h32, public_key, root_of, sha256, sign, test_secret_key, verify, wallet_secret_key,
};
use serde_json::Value;

const KAT_MESSAGE: &[u8] = b"KaspaLamportVault/v5-key-format/kat";
/// Spec section 8.2: the wallet KAT master seed is SHA256 of this text (a public test seed).
const WALLET_KAT_SEED_TEXT: &[u8] = b"KaspaLamportVault/v5-wallet/kat-seed";

fn hex(bytes: &[u8]) -> String {
    bytes.iter().map(|b| format!("{b:02x}")).collect()
}

fn unhex(text: &str) -> Res<Vec<u8>> {
    let text = text.trim_start_matches("0x");
    (0..text.len()).step_by(2).map(|i| Ok(u8::from_str_radix(&text[i..i + 2], 16)?)).collect()
}

fn next_seed() -> Vec<u8> {
    [TEST_SEED, NEXT_SUFFIX].concat()
}

fn kat() {
    let secret = test_secret_key(TEST_SEED);
    let public = public_key(&secret);
    let chunks = chunk_roots(&public);
    let message = sha256(&[KAT_MESSAGE]);
    let (signature, opposite) = sign(&secret, &message);
    let root = root_of(&public);
    assert!(verify(&root, &message, &signature, &opposite));
    println!("s[0][0]                {}", hex(&secret[0][0]));
    println!("P[0][0]                {}", hex(&public[0][0]));
    println!("P[255][1]              {}", hex(&public[255][1]));
    println!("chunkRoot[0]           {}", hex(&chunks[0]));
    println!("chunkRoot[15]          {}", hex(&chunks[15]));
    println!("root (test seed)       {}", hex(&root));
    println!("root (next test seed)  {}", hex(&root_of(&public_key(&test_secret_key(&next_seed())))));
    println!("KAT message            {}", hex(&message));
    println!("SHA256(signature)      {}", hex(&sha256(&[&signature])));
    println!("SHA256(opposite)       {}", hex(&sha256(&[&opposite])));
}

fn wallet_kat() {
    let seed = sha256(&[WALLET_KAT_SEED_TEXT]);
    let key = |account: u32, generation: u32| wallet_secret_key(&seed, account, generation);
    let g0 = key(0, 0);
    println!("master_seed            {}", hex(&seed));
    println!("s[a0][g0][0][0]        {}", hex(&g0[0][0]));
    println!("s[a0][g0][0][1]        {}", hex(&g0[0][1]));
    println!("s[a0][g0][255][1]      {}", hex(&g0[255][1]));
    println!("s[a0][g1][0][0]        {}", hex(&key(0, 1)[0][0]));
    println!("s[a1][g0][0][0]        {}", hex(&key(1, 0)[0][0]));
    println!("root[a0][g0]           {}", hex(&root_of(&public_key(&g0))));
    println!("root[a0][g1]           {}", hex(&root_of(&public_key(&key(0, 1)))));
    println!("root[a1][g0]           {}", hex(&root_of(&public_key(&key(1, 0)))));
}

fn field(case: &Value, key: &str) -> Res<Vec<u8>> {
    unhex(case[key].as_str().ok_or_else(|| format!("missing {key}"))?)
}

/// One oracle case: the verdicts must agree, and every valid witness must be
/// exactly what this implementation signs for the same digest.
fn check_case(case: &Value, own_root: &H32, own_secret: &[[H32; 2]]) -> Res<()> {
    let name = case["name"].as_str().unwrap_or("?");
    let root = h32(&field(case, "root")?);
    let message = h32(&field(case, "digest")?);
    let (signature, opposite) = (field(case, "signature")?, field(case, "opposite")?);
    let oracle_valid = case["lamport_valid"].as_bool().ok_or("lamport_valid")?;
    if verify(&root, &message, &signature, &opposite) != oracle_valid {
        return Err(format!("{name}: verdict differs from the oracle").into());
    }
    if oracle_valid && (root != *own_root || sign(own_secret, &message) != (signature, opposite)) {
        return Err(format!("{name}: valid witness differs from the reference signature").into());
    }
    Ok(())
}

fn check(path: &str) -> Res<()> {
    let cases: Value = serde_json::from_str(&std::fs::read_to_string(path)?)?;
    let cases = cases.as_array().ok_or("expected a JSON array")?;
    let secret = test_secret_key(TEST_SEED);
    let own_root = root_of(&public_key(&secret));
    let mut valid = 0;
    for case in cases {
        check_case(case, &own_root, &secret)?;
        valid += usize::from(case["lamport_valid"].as_bool().unwrap_or(false));
    }
    println!(
        "v5ref: {} cases agree with the oracle ({valid} valid witnesses re-signed identically); root {}",
        cases.len(),
        hex(&own_root)
    );
    Ok(())
}

fn main() -> Res<()> {
    let argv: Vec<String> = std::env::args().collect();
    match argv.iter().map(String::as_str).collect::<Vec<_>>().as_slice() {
        [_, "kat"] => {
            kat();
            Ok(())
        }
        [_, "wallet-kat"] => {
            wallet_kat();
            Ok(())
        }
        [_, "check", path] => check(path),
        _ => Err("usage: v5ref kat | v5ref wallet-kat | v5ref check <cases.json>".into()),
    }
}
