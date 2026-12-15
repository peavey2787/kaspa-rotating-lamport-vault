"""Import paths shared by the Design D wallet modules and the testnet harness."""
import sys
from pathlib import Path

DESIGN_D = Path(__file__).resolve().parent.parent
LAMPORT = DESIGN_D.parent
for path in (DESIGN_D, LAMPORT / "wallet"):
    if str(path) not in sys.path:
        sys.path.insert(0, str(path))
