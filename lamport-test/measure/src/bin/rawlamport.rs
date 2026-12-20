//! Lower bound on the Lamport verifier's script size: the v5 hash-list
//! verification (V5-KEY-FORMAT.md section 6) hand-assembled with the official
//! ScriptBuilder and run in the official TxScriptEngine. Analysis tooling only:
//! no vault uses this script, and it checks the Lamport signature alone (the
//! 32-byte message is pushed by the witness here; the vault computes it).
//!
//! Every verdict is compared with the specification reference (`v5key`):
//! a valid signature, all 256 single-bit forgeries, the valid signature
//! against all 256 one-bit-different messages, random two-bit forgeries,
//! tampered secrets and opposite hashes, items of the wrong length, missing,
//! extra and reordered items, secrets in place of opposite hashes, another
//! key, boundary messages, and random messages. Cases the verifier cannot
//! see alone (the message length, push encodings) are reported separately.
//!
//! Usage: rawlamport

use kaspa_consensus_core::hashing::sighash::SigHashReusedValuesUnsync;
use kaspa_consensus_core::tx::PopulatedTransaction;
use kaspa_txscript::caches::Cache;
use kaspa_txscript::opcodes::codes::{
    Op2, Op3, OpCat, OpDiv, OpDrop, OpDup, OpEndIf, OpEqual, OpEqualVerify, OpFalse, OpFromAltStack, OpIf, OpMod, OpNip, OpOver,
    OpPick, OpRoll, OpRot, OpSHA256, OpSize, OpSubstr, OpSwap, OpToAltStack,
};
use kaspa_txscript::script_builder::ScriptBuilder;
use kaspa_txscript::{EngineFlags, TxScriptEngine};
use lamport_vault_measure::Res;
use lamport_vault_measure::v5key::{BITS, BITS_PER_CHUNK, H32, TEST_SEED, public_key, root_of, sha256, sign, test_secret_key, verify};

const WORD: i64 = 32;
const CHUNKS: usize = BITS / BITS_PER_CHUNK;
/// The engine allows at most 244 stack items, so one witness item carries two
/// bits: P[i][1-m_i] || s[i][m_i] || P[i+1][1-m_i+1] || s[i+1][m_i+1].
const BITS_PER_ITEM: usize = 2;
const ITEM: i64 = 2 * WORD * BITS_PER_ITEM as i64;
const RANDOM_MESSAGES: u32 = 64;
const RANDOM_PAIRS: u32 = 64;

/// Witness items in push order (i ascending), so bit 255's item is on top.
type Items = Vec<Vec<u8>>;

fn items(signature: &[u8], opposite: &[u8]) -> Items {
    let word = |data: &[u8], k: usize| data[32 * k..32 * k + 32].to_vec();
    (0..BITS)
        .step_by(BITS_PER_ITEM)
        .map(|i| (i..i + BITS_PER_ITEM).flat_map(|k| [word(opposite, k), word(signature, k)]).flatten().collect())
        .collect()
}

/// Pushes X[start..start + 32] of the item `depth` below the top. The slice
/// fixes every word at 32 bytes.
fn word(b: &mut ScriptBuilder, depth: i64, start: i64) -> Res<()> {
    b.add_i64(depth)?.add_op(OpPick)?.add_i64(start)?.add_i64(start + WORD)?.add_op(OpSubstr)?;
    Ok(())
}

/// Alt stack (top first): acc, msg, roots. Main: ..., X, v.
/// The leaves P'[i][0] || P'[i][1] are prepended to acc, so bits run from 255 down.
fn bit_step(b: &mut ScriptBuilder, offset: i64) -> Res<()> {
    word(b, 1, offset)?; // X v P
    word(b, 2, offset + WORD)?; // X v P s
    b.add_op(OpRot)?; // X P s v
    b.add_ops(&[OpDup, Op2, OpDiv, OpSwap, Op2, OpMod])?; // X P s v' bit
    b.add_ops(&[OpRot, OpSHA256])?; // X P v' bit h
    b.add_ops(&[Op3, OpRoll])?; // X v' bit h P
    b.add_op(OpRot)?; // X v' h P bit
    b.add_ops(&[OpIf, OpSwap, OpEndIf])?; // bit 1: P || h; bit 0: h || P
    b.add_ops(&[OpCat, OpFromAltStack, OpCat, OpToAltStack])?; // acc = pair || acc
    Ok(())
}

/// Main: ..., X, v. Requires X to be exactly ITEM bytes, runs its bits from
/// the last, then removes X.
fn item_step(b: &mut ScriptBuilder) -> Res<()> {
    b.add_ops(&[OpOver, OpSize])?.add_i64(ITEM)?.add_ops(&[OpEqualVerify, OpDrop])?;
    for k in (0..BITS_PER_ITEM as i64).rev() {
        bit_step(b, 2 * WORD * k)?;
    }
    b.add_op(OpNip)?;
    Ok(())
}

/// Main gains v = unsigned(msg[j]); acc and msg return to the alt stack.
fn load_byte(b: &mut ScriptBuilder, j: usize) -> Res<()> {
    b.add_ops(&[OpFromAltStack, OpFromAltStack, OpDup])?; // acc msg msg
    b.add_i64(j as i64)?.add_i64(j as i64 + 1)?.add_op(OpSubstr)?;
    b.add_data(&[0])?.add_op(OpCat)?; // little-endian with a zero sign byte: 0..255
    b.add_ops(&[OpRot, OpRot, OpToAltStack, OpToAltStack])?;
    Ok(())
}

/// roots = SHA256(acc) || roots; acc is consumed.
fn close_chunk(b: &mut ScriptBuilder) -> Res<()> {
    b.add_ops(&[OpFromAltStack, OpSHA256, OpFromAltStack, OpFromAltStack, OpRot, OpSwap, OpCat, OpToAltStack, OpToAltStack])?;
    Ok(())
}

fn verifier(root: &H32) -> Res<Vec<u8>> {
    let mut b = ScriptBuilder::new();
    b.add_ops(&[OpFalse, OpToAltStack, OpToAltStack])?; // alt: roots = "", msg
    for c in (0..CHUNKS).rev() {
        b.add_ops(&[OpFalse, OpToAltStack])?; // acc = ""
        for j in (2 * c..2 * c + 2).rev() {
            load_byte(&mut b, j)?;
            for _ in 0..8 / BITS_PER_ITEM {
                item_step(&mut b)?;
            }
            b.add_op(OpDrop)?;
        }
        close_chunk(&mut b)?;
    }
    b.add_ops(&[OpFromAltStack, OpDrop, OpFromAltStack, OpSHA256])?.add_data(root)?.add_op(OpEqual)?;
    Ok(b.drain())
}

fn witness(items: &Items, message: &H32) -> Res<Vec<u8>> {
    let mut b = ScriptBuilder::new();
    for item in items {
        b.add_data(item)?;
    }
    b.add_data(message)?;
    Ok(b.drain())
}

/// (accepted, script units) of the witness pushes followed by the verifier.
fn run(verifier: &[u8], items: &Items, message: &H32) -> Res<(bool, u64)> {
    let script = [witness(items, message)?, verifier.to_vec()].concat();
    let cache = Cache::new(16);
    let reused = SigHashReusedValuesUnsync::new();
    let mut vm = TxScriptEngine::<PopulatedTransaction<'_>, _>::from_script(&script, &reused, &cache, EngineFlags::default());
    let accepted = vm.execute().is_ok();
    Ok((accepted, vm.used_script_units().0))
}

fn flip_bit(message: &H32, i: usize) -> H32 {
    let mut m = *message;
    m[i / 8] ^= 0x80 >> (i % 8);
    m
}

/// The reference verdict on the same bytes: every item ITEM long, then V5-KEY-FORMAT.md section 6.
fn reference(root: &H32, message: &H32, items: &Items) -> bool {
    if items.len() != BITS / BITS_PER_ITEM || items.iter().any(|x| x.len() != ITEM as usize) {
        return false;
    }
    let words: Vec<&[u8]> = items.iter().flat_map(|x| x.chunks(WORD as usize)).collect();
    let signature: Vec<u8> = words.iter().skip(1).step_by(2).flat_map(|w| w.iter().copied()).collect();
    let opposite: Vec<u8> = words.iter().step_by(2).flat_map(|w| w.iter().copied()).collect();
    verify(root, message, &signature, &opposite)
}

/// The raw verdict must equal the reference verdict and `expected`.
fn agree(verifier: &[u8], root: &H32, message: &H32, items: &Items, expected: bool, name: &str) -> Res<()> {
    let (accepted, _) = run(verifier, items, message)?;
    let reference = reference(root, message, items);
    if accepted != reference || accepted != expected {
        return Err(format!("{name}: raw {accepted}, reference {reference}, expected {expected}").into());
    }
    Ok(())
}

fn main() -> Res<()> {
    let secret = test_secret_key(TEST_SEED);
    let root = root_of(&public_key(&secret));
    let script = verifier(&root)?;
    let message = sha256(&[b"rawlamport/message"]);
    let (signature, opposite) = sign(&secret, &message);
    let valid = items(&signature, &opposite);
    let mut checked = 0;
    let mut check = |m: &H32, x: &Items, expected: bool, name: &str| -> Res<()> {
        checked += 1;
        agree(&script, &root, m, x, expected, name)
    };
    check(&message, &valid, true, "valid")?;
    forgeries(&secret, &message, &valid, &mut check)?;
    tampers(&message, &valid, &mut check)?;
    encodings(&message, &valid, &mut check)?;
    messages(&secret, &mut check)?;
    let divergences = outside_the_verifier(&script, &message, &valid)?;
    let (_, units) = run(&script, &valid, &message)?;
    println!(
        "rawlamport: {checked} verdicts agree with the v5 reference (valid, forgeries, tampers, encodings, boundary and random messages)"
    );
    for line in divergences {
        println!("  {line}");
    }
    println!("verifier script bytes     {}", script.len());
    println!("verifier bytes per bit    {:.1}", script.len() as f64 / BITS as f64);
    println!(
        "witness push bytes        {} ({} items of {ITEM} B + the 32-byte message)",
        witness(&valid, &message)?.len(),
        valid.len()
    );
    println!("script units (valid)      {units}");
    Ok(())
}

type Check<'a> = dyn FnMut(&H32, &Items, bool, &str) -> Res<()> + 'a;

/// Signatures over other messages: every one-bit change re-signed, the valid
/// signature against every one-bit-different message, and two-bit changes.
fn forgeries(secret: &[[H32; 2]], message: &H32, valid: &Items, check: &mut Check) -> Res<()> {
    for i in 0..BITS {
        let (s, o) = sign(secret, &flip_bit(message, i));
        check(message, &items(&s, &o), false, &format!("signed over bit {i} flipped"))?;
        check(&flip_bit(message, i), valid, false, &format!("valid signature, message bit {i} flipped"))?;
    }
    for n in 0..RANDOM_PAIRS {
        let h = sha256(&[b"rawlamport/pair", &n.to_be_bytes()]);
        let (i, j) = (h[0] as usize, h[1] as usize);
        let other = if i == j { flip_bit(message, i) } else { flip_bit(&flip_bit(message, i), j) };
        let (s, o) = sign(secret, &other);
        check(message, &items(&s, &o), false, &format!("signed over bits {i} and {j} flipped"))?;
    }
    Ok(())
}

/// Byte-level changes to a valid witness.
fn tampers(message: &H32, valid: &Items, check: &mut Check) -> Res<()> {
    for (k, at, name) in [(0, 32, "secret 0"), (0, 0, "opposite 0"), (127, 64, "opposite 255"), (127, 96, "secret 255")] {
        let mut bad = valid.clone();
        bad[k][at] ^= 1;
        check(message, &bad, false, name)?;
    }
    let mut secrets_twice = valid.clone(); // the revealed secret also in the opposite-hash slot
    for x in &mut secrets_twice {
        let s0 = x[32..64].to_vec();
        x[..32].copy_from_slice(&s0);
    }
    check(message, &secrets_twice, false, "secret in place of the opposite hash")?;
    let mut swapped = valid.clone();
    swapped.swap(3, 4);
    check(message, &swapped, false, "two items swapped")?;
    let mut halves = valid.clone(); // the two bits inside one item swapped
    halves[9].rotate_left(64);
    check(message, &halves, false, "two bits swapped inside an item")?;
    Ok(())
}

/// Item count and length changes; the same bytes split differently.
fn encodings(message: &H32, valid: &Items, check: &mut Check) -> Res<()> {
    let mut shifted = valid.clone();
    let moved = shifted[0].pop().ok_or("empty item")?;
    shifted[1].insert(0, moved);
    check(message, &shifted, false, "items of 127 and 129 bytes")?;
    let mut longer = valid.clone();
    longer[5].push(0);
    check(message, &longer, false, "item with a trailing byte")?;
    let mut shorter = valid.clone();
    shorter[7].pop();
    check(message, &shorter, false, "item one byte short")?;
    let mut empty = valid.clone();
    empty[11] = Vec::new();
    check(message, &empty, false, "empty item")?;
    check(message, &valid[1..].to_vec(), false, "first item missing")?;
    check(message, &valid[..valid.len() - 1].to_vec(), false, "last item missing")?;
    let mut merged = valid.clone();
    let second = merged.remove(1);
    merged[0].extend(second);
    check(message, &merged, false, "two items merged into 256 bytes")?;
    let other = test_secret_key(b"rawlamport/another-key");
    let (s, o) = sign(&other, message);
    check(message, &items(&s, &o), false, "valid signature under another key")?;
    Ok(())
}

/// Boundary and random messages, each valid and with one bit changed.
fn messages(secret: &[[H32; 2]], check: &mut Check) -> Res<()> {
    let mut all = vec![[0u8; 32], [0xff; 32], [0x55; 32], [0xaa; 32], [0x80; 32], [0x01; 32]];
    all.extend((0..RANDOM_MESSAGES).map(|n| sha256(&[b"rawlamport/random", &n.to_be_bytes()])));
    for (n, m) in all.iter().enumerate() {
        let (s, o) = sign(secret, m);
        check(m, &items(&s, &o), true, &format!("message {n} valid"))?;
        check(&flip_bit(m, n % BITS), &items(&s, &o), false, &format!("message {n} wrong"))?;
    }
    Ok(())
}

/// What this standalone verifier does on inputs its vault would never give
/// it: the reference cannot express these, so they are reported, not compared.
fn outside_the_verifier(script: &[u8], message: &H32, valid: &Items) -> Res<Vec<String>> {
    let mut lines = Vec::new();
    let raw = |m: &[u8], x: &Items| -> Res<bool> {
        let s = witness(x, &[0u8; 32])?;
        let pushes = [&s[..s.len() - 33], &push(m)[..]].concat();
        let full = [pushes, script.to_vec()].concat();
        let cache = Cache::new(16);
        let reused = SigHashReusedValuesUnsync::new();
        let mut vm = TxScriptEngine::<PopulatedTransaction<'_>, _>::from_script(&full, &reused, &cache, EngineFlags::default());
        Ok(vm.execute().is_ok())
    };
    let longer = [&message[..], &[0x99]].concat();
    lines.push(format!(
        "33-byte message whose first 32 bytes are signed: {} (the vault computes a 32-byte digest)",
        verdict(raw(&longer, valid)?)
    ));
    lines.push(format!("31-byte message: {}", verdict(raw(&message[..31], valid)?)));
    let mut extra = vec![vec![1u8]];
    extra.extend(valid.iter().cloned());
    lines.push(format!(
        "an extra item below the witness: {} (standalone execute; P2SH requires a clean stack)",
        verdict(raw(message, &extra)?)
    ));
    Ok(lines)
}

fn push(data: &[u8]) -> Vec<u8> {
    let mut b = ScriptBuilder::new();
    b.add_data(data).expect("push");
    b.drain()
}

fn verdict(accepted: bool) -> &'static str {
    if accepted { "accepted" } else { "rejected" }
}
