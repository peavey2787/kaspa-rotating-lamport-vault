LAMPORT TEST FOLDER REPLACEMENT

This ZIP contains the complete replacement set. It is intentionally flat:
extract ALL files directly into the Lamport Test folder you already created.
Do not extract into the contracts folder, and do not create another nested folder.

Files included:
- lamport-fixed-zero-message.sil                 replacement contract source
- generate_lamport_reconstructed_test.py         deterministic vector generator
- lamport-constructor-args.json                  generated constructor argument
- lamport-spend-args.json                        generated witness arguments
- lamport-fixed-zero-message.test.json           debugger test
- lamport-test-manifest.json                     test metadata
- README.txt                                     these instructions

The generator writes its outputs beside itself, so it can be run from any
working directory:
  py ".\PATH-TO-YOUR-LAMPORT-TEST-FOLDER\generate_lamport_reconstructed_test.py"

IMPORTANT: The test files are deterministic disposable vectors, not real keys.
Never use them to protect funds.

To compile and run, first open PowerShell in the main "learning covenants"
project directory. Replace <LAMPORT_TEST_FOLDER> below with the exact folder
name/path where you extracted this ZIP:

  cargo run --release --manifest-path ".\silverscript-master\Cargo.toml" -p silverscript-lang --bin silverc -- ".\<LAMPORT_TEST_FOLDER>\lamport-fixed-zero-message.sil" --constructor-args ".\<LAMPORT_TEST_FOLDER>\lamport-constructor-args.json" -o ".\<LAMPORT_TEST_FOLDER>\lamport-fixed-zero-message.json"

  cargo run --manifest-path ".\silverscript-master\debugger\cli\Cargo.toml" --bin silverscript-cli-debugger -- ".\<LAMPORT_TEST_FOLDER>\lamport-fixed-zero-message.sil" --test-file ".\<LAMPORT_TEST_FOLDER>\lamport-fixed-zero-message.test.json" --run-all

The contract is an experimental implementation. Compilation and debugger success
must be demonstrated locally; the package does not claim either has happened.

----------------------------------------------------------------------
TRANSACTION-BOUND VERIFIER (current stage)

lamport-message-merkle.sil no longer takes a message argument. It builds the
signed digest from transaction introspection; the byte format is specified in
TX-DIGEST-FORMAT.md. generate_lamport_reconstructed_test.py is the independent
Python oracle (reads the compiled redeem script to derive the vault P2SH SPK).

Full validation from the project root:
  run-all-windows.cmd      (Windows)
  ./run-all-linux.sh       (Linux / Git Bash)

Successor rules: SUCCESSOR-RULES.md. Measured costs: COST-MEASUREMENTS.md
(tool in measure/, analysis only). Debugger runs take ~47 s per test.

----------------------------------------------------------------------
FEE STUDY (fee-study/)

Lower-fee variants of the Lamport check, composed from this baseline
contract (whose binding and successor code they reuse verbatim), each run
against the same security cases with the official debugger and measured
for fee, size, script units and wall-clock. Findings and recommendation:
fee-study/FEE-STUDY.md. The run-all scripts also rebuild, test and measure
every variant. The baseline contract is unchanged.

----------------------------------------------------------------------
HARDENING (current stage)

fee-study/V5-KEY-FORMAT.md   v5 key, witness and verification, written for
                             independent cryptographic review, with
                             known-answer values checked on every run.
MAINNET-COMPATIBILITY.md     every opcode, covenant feature, limit and mass
                             rule v5 relies on, against rusty-kaspa v2.1.0
                             (verified vs assumed).
fee-study/results/artifact-manifest.json
                             fingerprints of the exact files that passed the
                             security suite; measure and the wallet refuse
                             anything else.
wallet/                      recoverable wallet reference implementation and
                             lifecycle tests (wallet/WALLET.md). The run-all
                             scripts run the tests and replay the wallet's
                             transactions in the official debugger.
