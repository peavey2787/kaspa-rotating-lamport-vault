#!/usr/bin/env python3
"""Design D (experimental) prototype runner. v5 and v3 files are only read.

  run_d.py build     compose, compile, write the oracle's transactions and debugger cases
  run_d.py suite     official debugger: every Design D input of every transaction, and the 256 bit cases
  run_d.py reasons   debugger failure reports: the source line that rejects each negative input
  run_d.py check     dvault: covenant rules + every input's script per transaction (official crates)
  run_d.py measure   dvault: official MassCalculator per measured transaction
"""
import json
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))  # run with -I: import only this prototype's modules
import compose  # noqa: E402
import d_model as m  # noqa: E402

TOOLS = HERE.parent.parent / "silverscript-master" / "target" / "release"
RESULTS = HERE / "results"
SOURCE = "d-lineage-vault.sil"
FILES = {"matrix": ("d-transactions.json", "d-lineage-vault.test.json"),
         "bits": ("d-bits.transactions.json", "d-lineage-vault.bits.test.json")}
REASONS = "d-lineage-vault.reasons.test.json"
INBOX_SOURCE = "d-inbox.sil"
INBOX_TESTS = "d-inbox.test.json"
SHARDS = 14  # concurrent debugger processes (each case recompiles per D input)


def run(*args, check=True) -> str:
    done = subprocess.run([str(a) for a in args], cwd=HERE, stdin=subprocess.DEVNULL, capture_output=True, text=True)
    if check and done.returncode != 0:
        raise SystemExit(f"command failed ({done.returncode}): {args}\n{done.stdout}{done.stderr}")
    return done.stdout


def write_json(name: str, value):
    (HERE / name).write_text(json.dumps(value, indent=1) + "\n")


def debugger_cases(records):
    """One debugger case per Design D input of every transaction whose covenant
    rules pass; the debugger aborts (cannot expect) a from_tx rejection."""
    cases = []
    for r in records:
        if r["expect"]["covenant_rules"] != "ok":
            continue
        for i, raw in enumerate(r["tx"]["inputs"]):
            if "constructor_args" not in raw:
                continue
            tx = json.loads(json.dumps(r["tx"]))
            tx["active_input_index"] = i
            cases.append({"name": f"{r['name']}#in{i}.{raw['d_entry']}", "function": raw["d_entry"],
                          "constructor_args": raw["constructor_args"], "args": raw["d_args"],
                          "tx": tx, "expect": r["expect"]["inputs"][i]})
    return cases


def inbox_debugger_cases(records):
    """One debugger case per inbox input (d-inbox.sil) of every transaction
    whose covenant rules pass. Vault inputs there carry their P2SH script."""
    template = m.Template()
    cases = []
    for r in records:
        if r["expect"]["covenant_rules"] != "ok":
            continue
        for i, raw in enumerate(r["tx"]["inputs"]):
            if "inbox_lineage" not in raw:
                continue
            tx = json.loads(json.dumps(r["tx"]))
            tx["active_input_index"] = i
            for vault in tx["inputs"]:  # the debugger compiles constructor args with the inbox source
                if "constructor_args" in vault:
                    root, lineage = (bytes.fromhex(a[2:]) for a in vault.pop("constructor_args"))
                    vault["utxo_script_hex"] = template.script_hex(root, lineage)
            cases.append({"name": f"{r['name']}#in{i}.sweep", "function": "sweep",
                          "constructor_args": [raw["inbox_lineage"]], "args": [], "tx": tx,
                          "expect": r["expect"]["inputs"][i]})
    return cases


def build():
    compose.compose()
    write_json("d-lineage-vault.ctor.json", [{"kind": "bytes", "value": list(m.Key("generation/0").root)},
                                             {"kind": "bytes", "value": list(m.NONE)}])
    run(TOOLS / "silverc", SOURCE, "--constructor-args", "d-lineage-vault.ctor.json", "-o", m.ARTIFACT.name)
    import d_scenarios
    world = d_scenarios.World()
    matrix = d_scenarios.all_cases(world)
    bits = d_scenarios.bit_coverage_cases(world)
    for name, records in (("matrix", matrix), ("bits", bits)):
        tx_file, test_file = FILES[name]
        write_json(tx_file, {"transactions": records})
        write_json(test_file, {"tests": debugger_cases(records)})
    write_json(INBOX_TESTS, {"tests": inbox_debugger_cases(matrix)})
    negatives = [dict(c, expect="pass") for c in debugger_cases(matrix) if c["expect"] == "fail"]
    write_json(REASONS, {"tests": negatives})
    print(f"{len(matrix)} transactions ({len(debugger_cases(matrix))} vault and {len(inbox_debugger_cases(matrix))} "
          f"inbox debugger cases), {len(bits)} bit transactions; "
          f"lineage C = {world.C}")


def run_all_sharded(test_file: str, source: str = SOURCE) -> str:
    """The debugger's --run-all over SHARDS slices of `test_file`, run
    concurrently; returns the concatenated output and a combined summary."""
    tests = json.loads((HERE / test_file).read_text())["tests"]
    shard_dir = RESULTS / "shards"
    shard_dir.mkdir(parents=True, exist_ok=True)
    paths = []
    for k in range(SHARDS):
        path = shard_dir / f"{k:02d}.{test_file}"
        path.write_text(json.dumps({"tests": tests[k::SHARDS]}))
        paths.append(path)
    cli = TOOLS / "silverscript-cli-debugger"
    with ThreadPoolExecutor(SHARDS) as pool:
        outs = list(pool.map(lambda p: run(cli, source, "--test-file", p, "--run-all", check=False), paths))
    for path in paths:
        path.unlink()
    body = "".join(outs)
    passed = sum(int(n) for n in re.findall(r"tests: (\d+) passed", body))
    failed = sum(int(n) for n in re.findall(r"passed, (\d+) failed", body))
    return body + f"\n{len(tests)} tests: {passed} passed, {failed} failed\n"


def suite():
    jobs = [(test_file, SOURCE) for _, test_file in FILES.values()] + [(INBOX_TESTS, INBOX_SOURCE)]
    for test_file, source in jobs:
        out = run_all_sharded(test_file, source)
        (RESULTS / test_file.replace(".json", ".suite.txt")).write_text(out)
        summary = out.strip().splitlines()[-1]
        print(f"{test_file}: {summary}")
        if not summary.endswith(" 0 failed"):
            raise SystemExit(f"{test_file}: debugger cases failed")


def failing_lines(out: str):
    """(case, source line) from each debugger failure report ("--> N:col")."""
    found, current, target = [], None, None
    for line in out.splitlines():
        if line.startswith("  RUN   "):
            current, target = line[8:], None
        elif (hit := re.search(r"--> (\d+):", line)) and current:
            target = hit.group(1)
        elif target and re.match(rf"\s*{target} \|", line):
            found.append((current, line.split("|", 1)[1].strip()))
            current = target = None
    return found


def reasons():
    """Runs every negative debugger case expecting success, so the debugger
    reports the source line that rejects it."""
    out = run_all_sharded(REASONS)
    (RESULTS / "reasons.raw.txt").write_text(out)
    found = failing_lines(out)
    lines = [f"{case}: {source}" for case, source in sorted(found)]
    lines.append(f"{len(found)} of {len(json.loads((HERE / REASONS).read_text())['tests'])} negative cases attributed")
    (RESULTS / "reasons.txt").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


def check():
    RESULTS.mkdir(exist_ok=True)
    for name, (tx_file, _) in FILES.items():
        out = run(m.DVAULT, "check", m.ARTIFACT.name, tx_file)
        (RESULTS / f"{name}.check.txt").write_text(out)
        print(f"{tx_file}: {out.strip().splitlines()[-1]}")


def measure():
    records = json.loads((HERE / FILES["matrix"][0]).read_text())["transactions"]
    names = [r["name"] for r in records if r["group"] == "measure"]
    out = run(m.DVAULT, "measure", m.ARTIFACT.name, FILES["matrix"][0], *names)
    RESULTS.mkdir(exist_ok=True)
    (RESULTS / "measurements.md").write_text(out)
    print(out)


if __name__ == "__main__":
    {"build": build, "suite": suite, "reasons": reasons, "check": check, "measure": measure}[sys.argv[1]]()
