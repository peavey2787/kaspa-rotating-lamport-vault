#!/usr/bin/env python3
"""Compose fee-study contract variants from the baseline contract.

Each variant reuses the baseline's transaction digest and successor code
verbatim (single source: ../lamport-message-merkle.sil) and replaces only the
Lamport verification section: the functions added before `entry spend`, the
entry's witness parameters and the body after the digest is computed.
The baseline file is read, never written.
"""
from pathlib import Path

HERE = Path(__file__).resolve().parent
BASELINE = HERE.parent / "lamport-message-merkle.sil"
VARIANTS = HERE / "variants"

ENTRY_HEADER = "    entry spend(byte[] signature, byte[] oppositeHashes, byte[32] nextRoot) {\n"
BODY_START = "        require(signature.length == 8192);\n"
CONTRACT_END = "    }\n}\n"


def split_baseline():
    text = BASELINE.read_text(encoding="utf-8")
    head, entry_and_rest = text.split(ENTRY_HEADER)
    entry_prologue, _ = entry_and_rest.split(BODY_START)
    assert text.endswith(CONTRACT_END)
    return head, entry_prologue


def compose(name: str) -> Path:
    head, prologue = split_baseline()
    part = (VARIANTS / f"{name}.part.sil").read_text(encoding="utf-8")
    functions, params, body = (s.strip("\n") + "\n" for s in part.split("// ----\n"))
    header = f"    entry spend({params.strip()}, byte[32] nextRoot) {{\n"
    source = head + functions + "\n" + header + prologue + body + CONTRACT_END
    out = HERE / f"{name}.sil"
    out.write_text(source, encoding="utf-8", newline="\n")
    return out

