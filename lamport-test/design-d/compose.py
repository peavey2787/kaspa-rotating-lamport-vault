#!/usr/bin/env python3
"""Compose the Design D contract: d-lineage-vault.part.sil supplies the
header, lineage rules and entries; v5's transaction digest and Lamport
verification functions are copied verbatim from
../fee-study/v5-lamport-hashlist-lean.sil, which is read, never written."""
from pathlib import Path

HERE = Path(__file__).resolve().parent
V5 = HERE.parent / "fee-study" / "v5-lamport-hashlist-lean.sil"
PART = HERE / "d-lineage-vault.part.sil"
OUT = HERE / "d-lineage-vault.sil"
SHARED_START = "    function lengthPrefixed("
SHARED_END = "    entry spend("


def v5_shared() -> str:
    """v5's digest and Lamport functions (lengthPrefixed .. lamportRoot)."""
    text = V5.read_text(encoding="utf-8")
    assert text.count(SHARED_START) == 1 and text.count(SHARED_END) == 1
    return text[text.index(SHARED_START):text.index(SHARED_END)]


def compose() -> Path:
    head, entries = PART.read_text(encoding="utf-8").split("// ----\n")
    OUT.write_text(head + v5_shared() + entries, encoding="utf-8", newline="\n")
    return OUT


if __name__ == "__main__":
    print(compose())
