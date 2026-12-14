#!/usr/bin/env python3
"""Fee-study driver (cross-platform; used by the root run-all scripts).

  run_study.py build   [variant ...]  compose, compile, write vectors
  run_study.py verify  [variant ...]  shared-code identity with the baseline,
                                      same security cases as the baseline,
                                      independent Rust check of hash-list keys
                                      and of V5-KEY-FORMAT.md's known answers
  run_study.py suite   [variant ...]  run every vector in the official debugger
                                      (plus the 256 bit-coverage cases where listed),
                                      then pin the passing files (artifact_pin)
  run_study.py measure                measure baseline + all variants, each
                                      variant only if its files are pinned

No variant names means all of VARIANTS. The baseline contract is only read.
"""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # run with -I: import only this study's own modules
import artifact_pin  # noqa: E402
import build_variants  # noqa: E402
import schemes  # noqa: E402
import study_oracle  # noqa: E402

LAMPORT = HERE.parent
TOOLS = LAMPORT.parent / "silverscript-master" / "target" / "release"
MEASURE = LAMPORT / "measure" / "target" / "release" / "lamport-vault-measure"
V5REF = LAMPORT / "measure" / "target" / "release" / "v5ref"
RESULTS = HERE / "results"
VARIANTS = list(schemes.SCHEMES)
# Bit-coverage suites run in the debugger: the recommendation, its fallback,
# and r1, which shows the suite detects unauthenticated bits.
BIT_SUITE_VARIANTS = ("v5-lamport-hashlist-lean", "v3-chunked-divbit", "r1-lamport-128bit")
PARALLEL_SUITES = 8
# Variants rejected for weakened security: verify requires their deviation
# from the baseline cases to be exactly accepted forgeries ("accept_forged_*").
REJECTED_VARIANTS = ("r1-lamport-128bit",)
# The one baseline case renamed in the study (a hash-list root is not a Merkle root).
RENAMED_CASES = {"reject_altered_merkle_root": "reject_altered_root"}
# Witness-tamper cases are scheme specific (Lamport: secret, opposite hash;
# W-OTS: first chain, checksum chain, public seed); every other case must match.
WITNESS_TAMPER = "reject_altered_"
MEASURED_CASES = ("valid_rotation_one_input_one_output", "valid_tx_bound_signature")
FIELDS = {
    "redeem": r"^redeem script bytes\s+(\d+)",
    "sigscr": r"^signature script bytes\s+(\d+)",
    "size": r"^serialized tx size \(estimated\)\s+(\d+)",
    "units": r"^script units used\s+(\d+)",
    "budget": r"^compute budget committed\s+(\d+)",
    "compute": r"^compute mass\s+(\d+)",
    "c_size": r"^  size term\s+(\d+)",
    "c_spk": r"^  output spk term\s+(\d+)",
    "c_budget": r"^  compute budget term\s+(\d+)",
    "transient": r"^transient mass \(raw/normalized\)\s+(\d+) / \d+",
    "transient_n": r"^transient mass \(raw/normalized\)\s+\d+ / (\d+)",
    "storage": r"^storage mass\s+(\d+)",
    "limiting": r"^fee-relevant mass\s+\d+\s+\(limiting: (\w+)\)",
    "fee": r"^minimum relay fee \(sompi\)\s+(\d+)",
    "ms": r"^validation wall-clock \(median\)\s+([\d.]+)",
}
COLUMNS = ("redeem", "sigscr", "size", "units", "budget", "compute", "c_size", "c_spk", "c_budget",
           "transient", "transient_n", "storage", "limiting", "fee", "ms")


def run(*args) -> str:
    done = subprocess.run([str(a) for a in args], cwd=HERE, stdin=subprocess.DEVNULL,
                          capture_output=True, text=True)
    if done.returncode != 0:
        raise SystemExit(f"command failed ({done.returncode}): {args}\n{done.stdout}{done.stderr}")
    return done.stdout


def build(variant: str):
    build_variants.compose(variant)
    study_oracle.write_ctor(variant)
    run(TOOLS / "silverc", f"{variant}.sil", "--constructor-args", f"{variant}.ctor.json", "-o", f"{variant}.json")
    study_oracle.write_tests(variant)


def check_shared(variant: str):
    """The variant source is the baseline's digest + successor code verbatim,
    and its entry runs that code before any variant-specific statement."""
    head, prologue = build_variants.split_baseline()
    text = (HERE / f"{variant}.sil").read_text(encoding="utf-8")
    if not text.startswith(head) or text.count("    entry ") != 1:
        raise SystemExit(f"{variant}: baseline digest/successor section altered")
    header = text.index("    entry spend(")
    if not text[header:].split("\n", 1)[0].endswith(", byte[32] nextRoot) {"):
        raise SystemExit(f"{variant}: entry signature changed")
    if not text[header:].split("\n", 1)[1].startswith(prologue):
        raise SystemExit(f"{variant}: entry no longer starts with requireSuccessor + txDigest")
    if not text.rstrip().endswith("require(reconstructedRoot == root);\n    }\n}"):
        raise SystemExit(f"{variant}: entry does not end with the root check")
    defined = set(re.findall(r"function (\w+)\(", head))
    added = set(re.findall(r"function (\w+)\(", text[len(head):header]))
    if defined & added:
        raise SystemExit(f"{variant}: redefines baseline functions {defined & added}")


def split_cases(path: Path):
    """(shared cases by name -> expectation, number of witness-tamper cases)."""
    cases = {RENAMED_CASES.get(t["name"], t["name"]): t["expect"] for t in json.loads(path.read_text())["tests"]}
    tamper = {n for n in cases if n.startswith(WITNESS_TAMPER) and n != "reject_altered_root"}
    if any(cases[n] != "fail" for n in tamper):
        raise SystemExit(f"{path.name}: a witness-tamper case does not expect failure")
    return {n: e for n, e in cases.items() if n not in tamper}, len(tamper)


def check_cases(variant: str) -> str:
    """Same transaction-binding and successor cases, with the same
    expectations, as the baseline, and at least as many witness tampers. A
    rejected variant must instead differ exactly by accepted forgeries."""
    base, base_tamper = split_cases(LAMPORT / "lamport-message-merkle.test.json")
    mine, my_tamper = split_cases(HERE / f"{variant}.test.json")
    forged = {n for n in mine if n.startswith("accept_forged_")}
    if variant in REJECTED_VARIANTS:
        unmatched = set(base) - set(mine)
        if not forged or {n.replace("accept_forged_", "reject_") for n in forged} != unmatched:
            raise SystemExit(f"{variant}: expected a forgery deviation from the baseline, got {unmatched} / {forged}")
        return f"REJECTED: accepts forgeries {sorted(forged)}"
    if forged or base != mine or my_tamper < base_tamper:
        raise SystemExit(f"{variant}: security cases differ from the baseline: {set(base.items()) ^ set(mine.items())}")
    return f"{len(mine) + my_tamper} cases incl. all 45 baseline cases"


def check_key_format_kat():
    """V5-KEY-FORMAT.md's known-answer blocks are exactly the reference output."""
    spec = (HERE / "V5-KEY-FORMAT.md").read_text(encoding="utf-8")
    for command in ("kat", "wallet-kat"):
        kat = run(V5REF, command).strip()
        if f"```\n{kat}\n```" not in spec:
            raise SystemExit(f"V5-KEY-FORMAT.md known-answer values differ from v5ref {command}")


def verify(variant: str):
    check_shared(variant)
    cases = check_cases(variant)
    records = HERE / f"{variant}.lamport-cases.json"
    detail = run(V5REF, "check", records).strip() if records.exists() else "no Rust reference (not a hash-list key)"
    print(f"{variant}: shared code identical; {cases}; {detail}")


def debugger(variant: str, test_file: str) -> str:
    out = run(TOOLS / "silverscript-cli-debugger", f"{variant}.sil", "--test-file", test_file, "--run-all")
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / test_file.replace(".json", ".suite.txt")).write_text(out)
    return f"{test_file}: {out.strip().splitlines()[-1]}"


def suites(names):
    jobs = [(v, f"{v}.test.json") for v in names]
    jobs += [(v, f"{v}.bits.test.json") for v in names if v in BIT_SUITE_VARIANTS]
    with ThreadPoolExecutor(PARALLEL_SUITES) as pool:
        for line in pool.map(lambda job: debugger(*job), jobs):
            print(line)
    artifact_pin.record(names)  # reached only if every suite passed
    print(f"pinned {len(names)} suite-verified variants in {artifact_pin.MANIFEST.name}")


def measure_row(name: str, artifact: Path, tests: Path, case: str) -> list:
    out = run(MEASURE, artifact, tests, case)
    values = {k: re.search(p, out, re.M).group(1) for k, p in FIELDS.items()}
    values["fee"] = f"{int(values['fee']) / 1e8:.5f}"
    return [name, case] + [values[c] for c in COLUMNS]


def measure():
    """Markdown table of every mass component (results/measurements.md)."""
    header = ["variant", "case"] + [c if c != "fee" else "feeKAS" for c in COLUMNS]
    targets = [("baseline", LAMPORT / "lamport-message-merkle.json", LAMPORT / "lamport-message-merkle.test.json")]
    for variant in VARIANTS:
        artifact_pin.check(variant)
    targets += [(v, HERE / f"{v}.json", HERE / f"{v}.test.json") for v in VARIANTS]
    rows = [measure_row(name, artifact, tests, case) for name, artifact, tests in targets for case in MEASURED_CASES]
    lines = ["| " + " | ".join(header) + " |", "|" + "---|" * len(header)]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "measurements.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    command, names = sys.argv[1], sys.argv[2:] or VARIANTS
    if command == "measure":
        measure()
    elif command == "suite":
        suites(names)
    else:
        if command == "verify":
            check_key_format_kat()
        for name in names:
            {"build": build, "verify": verify}[command](name)
