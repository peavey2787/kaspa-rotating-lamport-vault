#!/usr/bin/env bash
# Full validation: compile the Lamport vault contract, regenerate the
# independent oracle vectors, and run every debugger test; then rebuild,
# test and measure every fee-study variant (lamport-test/fee-study) and check
# the hand-assembled Lamport verifier against the v5 reference; then run
# the v5 wallet lifecycle tests and replay the wallet's transactions in the
# official debugger (lamport-test/wallet); then build, check, measure and
# debugger-test the experimental Design D prototype and its inbox address
# (lamport-test/design-d), attribute every rejection, then build dnet and
# run the testnet-layer and Design D wallet tests.
set -euo pipefail
cd "$(dirname "$0")"
T=lamport-test
cargo run --release -q --manifest-path silverscript-master/Cargo.toml -p silverscript-lang --bin silverc -- \
  "$T/lamport-message-merkle.sil" --constructor-args "$T/lamport-message-constructor-args.json" -o "$T/lamport-message-merkle.json"
python3 -I "$T/generate_lamport_reconstructed_test.py"
cargo run --release -q --manifest-path silverscript-master/debugger/cli/Cargo.toml --bin silverscript-cli-debugger -- \
  "$T/lamport-message-merkle.sil" --test-file "$T/lamport-message-merkle.test.json" --run-all
cargo build --release -q --manifest-path "$T/measure/Cargo.toml"
python3 -I -B "$T/fee-study/run_study.py" build
python3 -I -B "$T/fee-study/run_study.py" verify
python3 -I -B "$T/fee-study/run_study.py" suite
python3 -I -B "$T/fee-study/run_study.py" measure
cargo clippy --release -q --manifest-path "$T/measure/Cargo.toml" --all-targets -- -D warnings
"$T/measure/target/release/rawlamport"
python3 -I -B "$T/wallet/test_lifecycle.py"
cargo run --release -q --manifest-path silverscript-master/debugger/cli/Cargo.toml --bin silverscript-cli-debugger -- \
  "$T/fee-study/v5-lamport-hashlist-lean.sil" --test-file "$T/wallet/results/lifecycle.test.json" --run-all
python3 -I -B "$T/design-d/run_d.py" build
python3 -I -B "$T/design-d/run_d.py" check
python3 -I -B "$T/design-d/run_d.py" measure
python3 -I -B "$T/design-d/run_d.py" suite
python3 -I -B "$T/design-d/run_d.py" reasons
cargo clippy --release -q --manifest-path "$T/design-d/net/Cargo.toml" -- -D warnings
cargo build --release -q --manifest-path "$T/design-d/net/Cargo.toml"
python3 -I -B "$T/design-d/testnet/test_tn_wallet.py"
python3 -I -B "$T/design-d/dwallet/test_dwallet.py"
