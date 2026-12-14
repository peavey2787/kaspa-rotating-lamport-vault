"""Bridge to `vault-exec` (../measure/src/bin/vault-exec.rs): the official
Kaspa engine, mass calculator and transaction id for one vault transaction."""
import json
import subprocess
from pathlib import Path

TOOLS = Path(__file__).resolve().parent.parent / "measure" / "target" / "release"


def _binary() -> Path:
    for name in ("vault-exec.exe", "vault-exec"):
        if (TOOLS / name).exists():
            return TOOLS / name
    raise FileNotFoundError(f"vault-exec not built in {TOOLS}")


def run(artifact: Path, mode: str, case) -> dict:
    """mode 'preflight': masses and minimum fee with a placeholder witness of
    the real size (no script execution); 'execute': full script validation
    of the active input plus masses, fee and transaction id."""
    request = json.dumps({"mode": mode, "case": case})
    done = subprocess.run([str(_binary()), str(artifact)], input=request, capture_output=True, text=True, check=False)
    if done.returncode != 0 or not done.stdout.strip():
        raise RuntimeError(f"vault-exec failed: {done.stderr.strip()}")
    return json.loads(done.stdout)
