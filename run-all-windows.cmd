@echo off
rem Full validation: compile the Lamport vault contract, regenerate the
rem independent oracle vectors, and run every debugger test; then rebuild,
rem test and measure every fee-study variant (lamport-test\fee-study) and check
rem the hand-assembled Lamport verifier against the v5 reference; then run
rem the v5 wallet lifecycle tests and replay the wallet's transactions in the
rem official debugger (lamport-test\wallet); then build, check, measure and
rem debugger-test the experimental Design D prototype and its inbox address
rem (lamport-test\design-d), attribute every rejection, then build dnet and
rem run the testnet-layer and Design D wallet tests.
setlocal
cd /d "%~dp0"
set T=lamport-test
cargo run --release -q --manifest-path silverscript-master\Cargo.toml -p silverscript-lang --bin silverc -- "%T%\lamport-message-merkle.sil" --constructor-args "%T%\lamport-message-constructor-args.json" -o "%T%\lamport-message-merkle.json" || exit /b 1
py -I "%T%\generate_lamport_reconstructed_test.py" || exit /b 1
cargo run --release -q --manifest-path silverscript-master\debugger\cli\Cargo.toml --bin silverscript-cli-debugger -- "%T%\lamport-message-merkle.sil" --test-file "%T%\lamport-message-merkle.test.json" --run-all || exit /b 1
cargo build --release -q --manifest-path "%T%\measure\Cargo.toml" || exit /b 1
py -I -B "%T%\fee-study\run_study.py" build || exit /b 1
py -I -B "%T%\fee-study\run_study.py" verify || exit /b 1
py -I -B "%T%\fee-study\run_study.py" suite || exit /b 1
py -I -B "%T%\fee-study\run_study.py" measure || exit /b 1
cargo clippy --release -q --manifest-path "%T%\measure\Cargo.toml" --all-targets -- -D warnings || exit /b 1
"%T%\measure\target\release\rawlamport" || exit /b 1
py -I -B "%T%\wallet\test_lifecycle.py" || exit /b 1
cargo run --release -q --manifest-path silverscript-master\debugger\cli\Cargo.toml --bin silverscript-cli-debugger -- "%T%\fee-study\v5-lamport-hashlist-lean.sil" --test-file "%T%\wallet\results\lifecycle.test.json" --run-all || exit /b 1
py -I -B "%T%\design-d\run_d.py" build || exit /b 1
py -I -B "%T%\design-d\run_d.py" check || exit /b 1
py -I -B "%T%\design-d\run_d.py" measure || exit /b 1
py -I -B "%T%\design-d\run_d.py" suite || exit /b 1
py -I -B "%T%\design-d\run_d.py" reasons || exit /b 1
cargo clippy --release -q --manifest-path "%T%\design-d\net\Cargo.toml" -- -D warnings || exit /b 1
cargo build --release -q --manifest-path "%T%\design-d\net\Cargo.toml" || exit /b 1
py -I -B "%T%\design-d\testnet\test_tn_wallet.py" || exit /b 1
py -I -B "%T%\design-d\dwallet\test_dwallet.py" || exit /b 1
