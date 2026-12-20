//! The v5 Lamport hash-list key format (lamport-test/fee-study/V5-KEY-FORMAT.md),
//! written from that specification, not from the Python oracle or the contract.
//! Shared by the `v5ref` reference checker and the `rawlamport` floor
//! measurement. Analysis tooling only.

use sha2::{Digest, Sha256};

pub type H32 = [u8; 32];

pub const BITS: usize = 256;
pub const BITS_PER_CHUNK: usize = 16;
/// Disposable test seed of the specification (never protects funds).
pub const TEST_SEED: &[u8] = b"silverscript-lamport-dynamic-message-test-v1";
pub const NEXT_SUFFIX: &[u8] = b"/generation/1";
/// Spec section 2.2: label of the wallet secret derivation.
const SECRET_LABEL: &[u8] = b"KaspaLamportVault/v5/secret";
const SHA256_BLOCK: usize = 64;

pub fn sha256(parts: &[&[u8]]) -> H32 {
    let mut h = Sha256::new();
    for part in parts {
        h.update(part);
    }
    h.finalize().into()
}

/// Spec section "Test key derivation": s[i][b] = SHA256(seed || "/bit/" || u16be(i) || "/branch/" || "0"|"1").
pub fn test_secret_key(seed: &[u8]) -> Vec<[H32; 2]> {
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
pub fn wallet_secret_key(seed: &[u8], account: u32, generation: u32) -> Vec<[H32; 2]> {
    let secret = |i: u16, b: u8| {
        let message = [SECRET_LABEL, &account.to_be_bytes(), &generation.to_be_bytes(), &i.to_be_bytes(), &[b]].concat();
        hmac_sha256(seed, &message)
    };
    (0..BITS as u16).map(|i| [secret(i, 0), secret(i, 1)]).collect()
}

/// Spec section "Public key": P[i][b] = SHA256(s[i][b]).
pub fn public_key(secret: &[[H32; 2]]) -> Vec<[H32; 2]> {
    secret.iter().map(|pair| [sha256(&[&pair[0]]), sha256(&[&pair[1]])]).collect()
}

/// Spec section "Root": chunk c hashes P[i][0] || P[i][1] for its 16 bits in
/// ascending i; the root hashes the 16 chunk roots in ascending c.
pub fn chunk_roots(public: &[[H32; 2]]) -> Vec<H32> {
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

pub fn root_of(public: &[[H32; 2]]) -> H32 {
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
pub fn sign(secret: &[[H32; 2]], message: &H32) -> (Vec<u8>, Vec<u8>) {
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

pub fn h32(bytes: &[u8]) -> H32 {
    let mut out = [0u8; 32];
    out.copy_from_slice(bytes);
    out
}

/// Spec section "Verification": rebuild P from the witness and the message bits, recompute the root.
pub fn verify(root: &H32, message: &H32, signature: &[u8], opposite: &[u8]) -> bool {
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
