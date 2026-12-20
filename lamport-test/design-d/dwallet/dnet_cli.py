"""The Rust harness (net/dnet) as the wallet sees it: one JSON object per call."""
import json
import os
import subprocess
import tempfile
import time

from . import paths

DNET = paths.DESIGN_D / "net" / "target" / "release" / "dnet"
ARTIFACT = paths.DESIGN_D / "d-lineage-vault.json"
RETRIES = 5


def dnet(*args, rpc_url=None) -> dict:
    """Runs dnet (against `rpc_url` if given, else a resolver node); retries
    connection problems, never a node's verdict."""
    env = dict(os.environ, DNET_RPC_URL=rpc_url) if rpc_url else None
    out = {}
    for attempt in range(RETRIES):
        done = subprocess.run([str(DNET), *map(str, args)], capture_output=True, text=True, env=env)
        if not done.stdout.strip():
            raise RuntimeError(f"dnet {args[0]} gave no answer (exit {done.returncode}): {done.stderr.strip()}")
        out = json.loads(done.stdout.strip().splitlines()[-1])
        if "error" not in out or "node refused" in out["error"] or attempt == RETRIES - 1:
            return out
        time.sleep(3)
    return out


def submit_record(name: str, tx, dry_run: bool) -> dict:
    """`dnet submit`: official engine and mass calculator; broadcasts unless dry_run.
    A dry run is offline and a pure function of the transaction."""
    fd, path = tempfile.mkstemp(suffix=".json")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump({"name": name, "tx": tx}, f)
        return dnet("submit", ARTIFACT, path, *(["--dry-run"] if dry_run else []))
    finally:
        os.unlink(path)
