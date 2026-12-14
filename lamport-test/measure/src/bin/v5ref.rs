//! Independent reference implementation of the v5 Lamport hash-list key format
//! (lamport-test/fee-study/V5-KEY-FORMAT.md), written from that specification,
//! not from the Python oracle or the contract. Analysis tooling only.
//!
//! Usage:
//!   v5ref kat                  print the specification's known-answer values
//!   v5ref wallet-kat           print the wallet-derivation known-answer values (section 2.2)
//!   v5ref check <cases.json>   differential check against the Python oracle

use std::error::Error;

use serde_json::Value;
use sha2::{Digest, Sha256};

type Res<T> = Result<T, Box<dyn Error>>;
type H32 = [u8; 32];

const BITS: usize = 256;
const BITS_PER_CHUNK: usize = 16;
/// Disposable test seed of the specification (never protects funds).
const TEST_SEED: &[u8] = b"silverscript-lamport-dynamic-message-test-v1";
const NEXT_SUFFIX: &[u8] = b"/generation/1";
const KAT_MESSAGE: &[u8] = b"KaspaLamportVault/v5-key-format/kat";
/// Spec section 2.2: label of the wallet secret derivation.
const SECRET_LABEL: &[u8] = b"KaspaLamportVault/v5/secret";
/// Spec section 8.2: the wallet KAT master seed is SHA256 of this text (a public test seed).
const WALLET_KAT_SEED_TEXT: &[u8] = b"KaspaLamportVault/v5-wallet/kat-seed";
const SHA256_BLOCK: usize = 64;

fn sha256(parts: &[&[u8]]) -> H32 {
    let mut h = Sha256::new();
    for part in parts {
        h.update(part);
    }
    h.finalize().into()
}

/// Spec section "Test key derivation": s[i][b] = SHA256(seed || "/bit/" || u16be(i) || "/branch/" || "0"|"1").
fn test_secret_key(seed: &[u8]) -> Vec<[H32; 2]> {
    (0..BITS as u16)
        .map(|i| {
            let index = i.to_be_bytes();
            [sha256(&[seed, b"/bit/", &index, b"/branch/0"]), sha256(&[seed, b"/bit/", &index, b"/branch/1"])]
        })
        .collect()
}

/// HMAC-SHA256 as defined in RFC 2104 (block size 64, ipad 0x36, opad 0x5c).
fn hmac_sha256(key: &[u8], message: &[u8]) -> H32 {
    let mut block = [0u8; SHA256_BLOCK];
    if key.len() > SHA256_BLOCK {
        block[..32].copy_from_slice(&sha256(&[key]));
    } else {
        block[..key.len()].copy_from_slice(key);
    }
    let inner_pad: Vec<u8> = block.iter().map(|b| b ^ 0x36).collect();
    let outer_pad: Vec<u8> = block.iter().map(|b| b ^ 0x5c).collect();
    sha256(&[&outer_pad, &sha256(&[&inner_pad, message])])
}

/// Spec section 2.2: s[g][i][b] = HMAC-SHA256(seed, label || u32be(account) || u32be(g) || u16be(i) || u8(b)).
fn wallet_secret_key(seed: &[u8], account: u32, generation: u32) -> Vec<[H32; 2]> {
    let secret = |i: u16, b: u8| {
        let message = [SECRET_LABEL, &account.to_be_bytes(), &generation.to_be_bytes(), &i.to_be_bytes(), &[b]].concat();
        hmac_sha256(seed, &message)
    };
    (0..BITS as u16).map(|i| [secret(i, 0), secret(i, 1)]).collect()
}

/// Spec section "Public key": P[i][b] = SHA256(s[i][b]).
fn public_key(secret: &[[H32; 2]]) -> Vec<[H32; 2]> {
    secret.iter().map(|pair| [sha256(&[&pair[0]]), sha256(&[&pair[1]])]).collect()
}

/// Spec section "Root": chunk c hashes P[i][0] || P[i][1] for its 16 bits in
/// ascending i; the root hashes the 16 chunk roots in ascending c.
fn chunk_roots(public: &[[H32; 2]]) -> Vec<H32> {
    public
        .chunks(BITS_PER_CHUNK)
        .map(|chunk| {
            let mut h = Sha256::new();
            for pair in chunk {
                h.update(pair[0]);
                h.update(pair[1]);
            }
            h.finalize().into()
        })
        .collect()
}

fn root_of(public: &[[H32; 2]]) -> H32 {
    let mut h = Sha256::new();
    for chunk_root in chunk_roots(public) {
        h.update(chunk_root);
    }
    h.finalize().into()
}

/// Spec section "Bit order": bit i is bit (7 - i mod 8) of byte i / 8 (most significant first).
fn bit(message: &H32, i: usize) -> usize {
    usize::from((message[i / 8] >> (7 - i % 8)) & 1)
}

/// Spec section "Signing": signature = s[i][m_i] for all i; opposite = P[i][1 - m_i] for all i.
fn sign(secret: &[[H32; 2]], message: &H32) -> (Vec<u8>, Vec<u8>) {
    let public = public_key(secret);
    let mut signature = Vec::with_capacity(BITS * 32);
    let mut opposite = Vec::with_capacity(BITS * 32);
    for i in 0..BITS {
        let m = bit(message, i);
        signature.extend_from_slice(&secret[i][m]);
        opposite.extend_from_slice(&public[i][1 - m]);
    }
    (signature, opposite)
}

fn h32(bytes: &[u8]) -> H32 {
    let mut out = [0u8; 32];
    out.copy_from_slice(bytes);
    out
}

/// Spec section "Verification": rebuild P from the witness and the message bits, recompute the root.
fn verify(root: &H32, message: &H32, signature: &[u8], opposite: &[u8]) -> bool {
    if signature.len() != BITS * 32 || opposite.len() != BITS * 32 {
        return false;
    }
    let rebuilt: Vec<[H32; 2]> = (0..BITS)
        .map(|i| {
            let revealed = sha256(&[&signature[i * 32..i * 32 + 32]]);
            let other = h32(&opposite[i * 32..i * 32 + 32]);
            if bit(message, i) == 0 { [revealed, other] } else { [other, revealed] }
        })
        .collect();
    root_of(&rebuilt) == *root
}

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
    println!("v5ref: {} cases agree with the oracle ({valid} valid witnesses re-signed identically); root {}", cases.len(), hex(&own_root));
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
